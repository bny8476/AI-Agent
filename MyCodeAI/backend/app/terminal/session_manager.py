import os
import secrets
import shlex
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set

from backend.app.projects.manager import ProjectManager
from backend.app.security.arg_filter import validate_command_args
from backend.app.security.audit import (
    AuditPersistenceError,
    SecurityAuditRecord,
    SecurityAuditService,
)
from backend.app.security.command_runner import ALLOWED_COMMANDS, BLOCKED_COMMANDS
from backend.app.security.path_validator import PathValidator
from backend.app.terminal.sandbox import (
    SandboxedProcess,
    SandboxError,
    SandboxRunner,
    WindowsJobObjectSandboxRunner,
)

_BLOCKED_INTERPRETERS: Set[str] = {"cmd", "powershell", "pwsh", "bash", "sh", "zsh", "wscript", "cscript", "mshta"}
_BLOCKED_GIT_SUBCOMMANDS: Set[str] = {"config", "credential", "remote", "push", "clone"}
_BLOCKED_NPM_SUBCOMMANDS: Set[str] = {"exec", "publish", "login", "adduser", "config"}
_MAX_ARGS: int = 32
_MAX_ARG_LEN: int = 256


class TerminalError(Exception):
    """Base error for terminal session operations."""


class TerminalNotFoundError(TerminalError):
    """Raised when a session does not exist or is not owned by the user."""


class TerminalSecurityError(TerminalError):
    """Raised when a command or argument violates security policy."""


class TerminalLimitError(TerminalError):
    """Raised when session or command limits are exceeded."""


@dataclass
class TerminalSession:
    session_id: str
    owner_id: str
    project_id: str
    working_directory: str
    command: List[str] = field(default_factory=list)
    status: str = "idle"  # idle | running | completed | failed | stopped | timed_out
    stdout_buf: str = ""
    stderr_buf: str = ""
    stdout_total_chars: int = 0
    stderr_total_chars: int = 0
    exit_code: Optional[int] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    _proc: Optional[subprocess.Popen[str]] = field(default=None, repr=False)
    _sandbox: Optional[SandboxedProcess] = field(default=None, repr=False)
    _timer: Optional[threading.Timer] = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


class TerminalSessionManager:
    """Manages authenticated, workspace-scoped subprocess terminal sessions."""

    def __init__(
        self,
        max_sessions_per_user: int = 3,
        max_output_chars: int = 32_768,
        max_command_length: int = 512,
        default_timeout_seconds: int = 60,
        session_ttl_seconds: int = 1800,
        max_total_active_processes: int = 12,
        project_manager: Optional[ProjectManager] = None,
        audit_service: Optional[SecurityAuditService] = None,
        sandbox_runner: Optional[SandboxRunner] = None,
    ) -> None:
        self._max_sessions = max_sessions_per_user
        self._max_output = max_output_chars
        self._max_cmd_len = max_command_length
        self._default_timeout = default_timeout_seconds
        self._session_ttl = session_ttl_seconds
        self._max_total_active = max_total_active_processes
        self._projects = project_manager or ProjectManager()
        self._sessions: Dict[str, TerminalSession] = {}
        self._workspaces: Dict[str, tuple[str, str, float]] = {}
        self._manager_lock = threading.RLock()
        self._audit_service = audit_service or SecurityAuditService()
        self._sandbox_runner: SandboxRunner = sandbox_runner or self._default_sandbox_runner()

    @staticmethod
    def _default_sandbox_runner() -> SandboxRunner:
        """Select the default SandboxRunner from TERMINAL_SANDBOX (default: jobobject)."""
        from backend.app.terminal.sandbox import (
            PosixSandboxRunner,
            WindowsAppContainerSandboxRunner,
        )

        if os.name != "nt":
            return PosixSandboxRunner()
        mode = os.getenv("TERMINAL_SANDBOX", "jobobject").strip().lower()
        if mode == "appcontainer":
            return WindowsAppContainerSandboxRunner()
        return WindowsJobObjectSandboxRunner()

    def _cancel_timer(self, sess: TerminalSession) -> None:
        if sess._timer is not None:
            sess._timer.cancel()
            sess._timer = None

    def _terminate_process_tree(self, proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
            else:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass

    def _sync_process_state(self, sess: TerminalSession) -> None:
        """Poll running process and release slot if it exited naturally."""
        if sess._proc is not None and sess.status == "running":
            rc = sess._proc.poll()
            if rc is not None:
                self._cancel_timer(sess)
                sess.exit_code = rc
                sess.status = "completed" if rc == 0 else "failed"
                sess.updated_at = datetime.now(timezone.utc)
                sess._proc = None

    def cleanup_expired_sessions(self) -> int:
        """Remove non-running sessions older than session_ttl_seconds."""
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=self._session_ttl)
        removed = 0
        with self._manager_lock:
            to_remove = []
            for sid, sess in self._sessions.items():
                self._sync_process_state(sess)
                if sess.status != "running" and sess.updated_at < cutoff:
                    to_remove.append(sid)
            for sid in to_remove:
                sess = self._sessions.pop(sid, None)
                if sess is not None:
                    self._cancel_timer(sess)
                    with sess._lock:
                        sess.stdout_buf = ""
                        sess.stderr_buf = ""
                        sess._proc = None
                    removed += 1
        return removed

    def register_workspace(self, owner_id: str, folder_path: str) -> tuple[str, str]:
        validator = PathValidator(folder_path)
        token = secrets.token_urlsafe(24)
        expires_at = time.monotonic() + self._session_ttl
        with self._manager_lock:
            self._workspaces[token] = (owner_id, str(validator.root), expires_at)
        return token, validator.root.name or str(validator.root)

    def resolve_workspace(self, owner_id: str, workspace_token: str) -> str:
        now = time.monotonic()
        with self._manager_lock:
            expired = [k for k, (_, _, exp) in self._workspaces.items() if exp <= now]
            for k in expired:
                del self._workspaces[k]
            entry = self._workspaces.get(workspace_token)
            if not entry or entry[0] != owner_id:
                raise TerminalNotFoundError("Workspace session not found or expired.")
            return entry[1]

    def create_session(
        self,
        owner_id: str,
        project_id: Optional[str] = None,
        workspace_token: Optional[str] = None,
    ) -> TerminalSession:
        self.cleanup_expired_sessions()
        if workspace_token:
            workspace_path = self.resolve_workspace(owner_id, workspace_token)
            validator = PathValidator(workspace_path)
            session_project_id = workspace_token
        elif project_id:
            project = self._projects.get_project(project_id, owner_id=owner_id)
            validator = PathValidator(project.workspace_path)
            session_project_id = project_id
        else:
            raise TerminalSecurityError("Either project_id or workspace_token is required.")
        with self._manager_lock:
            user_sessions = [s for s in self._sessions.values() if s.owner_id == owner_id]
            if len(user_sessions) >= self._max_sessions:
                raise TerminalLimitError(
                    f"Maximum concurrent terminal sessions ({self._max_sessions}) reached."
                )
            session = TerminalSession(
                session_id=secrets.token_urlsafe(18),
                owner_id=owner_id,
                project_id=session_project_id,
                working_directory=str(validator.root),
            )
            self._sessions[session.session_id] = session
            return session

    def list_sessions(self, owner_id: str) -> List[TerminalSession]:
        self.cleanup_expired_sessions()
        with self._manager_lock:
            sessions = [s for s in self._sessions.values() if s.owner_id == owner_id]
            for s in sessions:
                self._sync_process_state(s)
            return sessions

    def get_session(self, session_id: str, owner_id: str) -> TerminalSession:
        with self._manager_lock:
            sess = self._sessions.get(session_id)
            if sess is None or sess.owner_id != owner_id:
                raise TerminalNotFoundError(f"Terminal session '{session_id}' not found.")
            self._sync_process_state(sess)
            return sess

    def _validate_command(self, command_str: str, working_directory: str) -> List[str]:
        if len(command_str) > self._max_cmd_len:
            raise TerminalLimitError("Command exceeds maximum allowed length.")
        args = shlex.split(command_str, posix=(os.name != "nt"))
        if not args:
            raise TerminalSecurityError("Empty command is not allowed.")
        try:
            validate_command_args(args, resolved_executable=shutil.which(args[0]))
        except ValueError as exc:
            raise TerminalSecurityError(str(exc)) from exc
        if len(args) > _MAX_ARGS:
            raise TerminalLimitError(f"Too many arguments (max {_MAX_ARGS}).")

        raw_exe = args[0]
        if "/" in raw_exe or "\\" in raw_exe or ":" in raw_exe:
            raise TerminalSecurityError("Executable path substitution is not allowed.")

        exe = Path(raw_exe).name.lower().removesuffix(".exe")
        if exe in BLOCKED_COMMANDS or exe in _BLOCKED_INTERPRETERS:
            raise TerminalSecurityError(f"Command '{exe}' is blocked.")
        if exe not in ALLOWED_COMMANDS:
            raise TerminalSecurityError(f"Command '{exe}' is not in the allowlist.")

        validator = PathValidator(working_directory)
        for arg in args[1:]:
            if len(arg) > _MAX_ARG_LEN:
                raise TerminalLimitError("Command argument exceeds maximum allowed length.")
            if ".." in Path(arg).parts:
                raise TerminalSecurityError("Path traversal ('..') is not allowed in arguments.")
            if not arg.startswith("-"):
                if Path(arg).is_absolute() or "/" in arg or "\\" in arg or ":" in arg:
                    try:
                        validator.validate(arg)
                    except Exception as exc:
                        raise TerminalSecurityError(
                            f"Argument '{arg}' accesses outside the project workspace."
                        ) from exc

        if exe == "python" and any(a == "-c" or a.startswith("-c") for a in args[1:]):
            raise TerminalSecurityError("Inline 'python -c' execution is not allowed.")
        if exe == "git":
            if any(a == "-c" or a.startswith("-c") for a in args[1:]):
                raise TerminalSecurityError("'git -c' configuration override is not allowed.")
            sub = next((a.lower() for a in args[1:] if not a.startswith("-")), None)
            if sub in _BLOCKED_GIT_SUBCOMMANDS:
                raise TerminalSecurityError(f"'git {sub}' is not allowed.")
        if exe == "npm":
            sub = next((a.lower() for a in args[1:] if not a.startswith("-")), None)
            if sub in _BLOCKED_NPM_SUBCOMMANDS:
                raise TerminalSecurityError(f"'npm {sub}' is not allowed.")

        return args

    def _reader_thread(self, sess: TerminalSession, stream, is_err: bool) -> None:
        try:
            for line in iter(stream.readline, ""):
                with sess._lock:
                    if is_err:
                        sess.stderr_total_chars += len(line)
                        sess.stderr_buf = (sess.stderr_buf + line)[-self._max_output :]
                    else:
                        sess.stdout_total_chars += len(line)
                        sess.stdout_buf = (sess.stdout_buf + line)[-self._max_output :]
                    sess.updated_at = datetime.now(timezone.utc)
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _on_timeout(self, session_id: str) -> None:
        with self._manager_lock:
            sess = self._sessions.get(session_id)
            if sess is None or sess.status != "running" or sess._proc is None:
                return
            proc = sess._proc
            self._terminate_process_tree(proc)
            sess.exit_code = proc.returncode
            sess.status = "timed_out"
            sess.updated_at = datetime.now(timezone.utc)
            sess._proc = None
            sess._timer = None

    def run_command(self, session_id: str, owner_id: str, command_str: str) -> TerminalSession:
        safe_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        }
        popen_kwargs: dict = {
            "cwd": None,
            "env": safe_env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "shell": False,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        with self._manager_lock:
            sess = self.get_session(session_id, owner_id)
            if sess.status == "stopped":
                raise TerminalLimitError("Cannot run commands in a stopped session.")
            if sess.status == "running" and sess._proc is not None and sess._proc.poll() is None:
                raise TerminalLimitError("A command is already running in this session.")
            try:
                args = self._validate_command(command_str, sess.working_directory)
            except TerminalSecurityError:
                self._audit_service.record_event(
                    SecurityAuditRecord(
                        event_type="validation.rejected",
                        outcome="denied",
                        source="terminal.session_manager",
                        user_id=owner_id or None,
                        session_id=session_id,
                        reason_code="COMMAND_VALIDATION_FAILED",
                    ),
                    fail_closed=False,
                )
                raise

            active_count = sum(
                1 for s in self._sessions.values()
                if s.status == "running" and s._proc is not None and s._proc.poll() is None
            )
            if active_count >= self._max_total_active:
                raise TerminalLimitError(
                    f"Maximum global active processes ({self._max_total_active}) reached."
                )

            try:
                self._audit_service.record_event(
                    SecurityAuditRecord(
                        event_type="policy.evaluated",
                        outcome="success",
                        source="terminal.session_manager",
                        user_id=owner_id or None,
                        session_id=session_id,
                        decision="ALLOW",
                        reason_code="PRE_EXECUTION_AUTHORIZED",
                    ),
                    fail_closed=True,
                )
            except AuditPersistenceError:
                raise TerminalError("Terminal execution blocked: security audit persistence failed.") from None

            popen_kwargs["cwd"] = sess.working_directory
            try:
                sandboxed = self._sandbox_runner.spawn(args, popen_kwargs)
                proc = sandboxed.proc
            except SandboxError as exc:
                self._audit_service.record_event(
                    SecurityAuditRecord(
                        event_type="terminal.command_failed",
                        outcome="failed",
                        source="terminal.session_manager",
                        user_id=owner_id or None,
                        session_id=session_id,
                        reason_code="SANDBOX_SETUP_FAILED",
                    ),
                    fail_closed=False,
                )
                raise TerminalError(str(exc)) from exc
            except Exception:
                self._audit_service.record_event(
                    SecurityAuditRecord(
                        event_type="terminal.command_failed",
                        outcome="failed",
                        source="terminal.session_manager",
                        user_id=owner_id or None,
                        session_id=session_id,
                        reason_code="PROCESS_START_FAILED",
                    ),
                    fail_closed=False,
                )
                raise
            self._audit_service.record_event(
                SecurityAuditRecord(
                    event_type="terminal.command_executed",
                    outcome="success",
                    source="terminal.session_manager",
                    user_id=owner_id or None,
                    session_id=session_id,
                    reason_code="PROCESS_STARTED",
                ),
                fail_closed=False,
            )
            now = datetime.now(timezone.utc)
            sess.command = args
            sess._proc = proc
            sess._sandbox = sandboxed
            sess.status = "running"
            sess.exit_code = None
            sess.started_at = now
            sess.updated_at = now

            timer = threading.Timer(self._default_timeout, self._on_timeout, args=(sess.session_id,))
            timer.daemon = True
            sess._timer = timer
            timer.start()

        threading.Thread(target=self._reader_thread, args=(sess, proc.stdout, False), daemon=True).start()
        threading.Thread(target=self._reader_thread, args=(sess, proc.stderr, True), daemon=True).start()
        return sess

    def get_output(
        self,
        session_id: str,
        owner_id: str,
        stdout_offset: int = 0,
        stderr_offset: int = 0,
    ) -> dict:
        sess = self.get_session(session_id, owner_id)
        with sess._lock:
            out_dropped = sess.stdout_total_chars - len(sess.stdout_buf)
            out_rel = max(0, stdout_offset - out_dropped)
            out_chunk = sess.stdout_buf[out_rel:]

            err_dropped = sess.stderr_total_chars - len(sess.stderr_buf)
            err_rel = max(0, stderr_offset - err_dropped)
            err_chunk = sess.stderr_buf[err_rel:]

            return {
                "session_id": sess.session_id,
                "status": sess.status,
                "exit_code": sess.exit_code,
                "stdout": out_chunk,
                "stderr": err_chunk,
                "stdout_offset": sess.stdout_total_chars,
                "stderr_offset": sess.stderr_total_chars,
            }

    def stop_session(self, session_id: str, owner_id: str) -> TerminalSession:
        with self._manager_lock:
            sess = self.get_session(session_id, owner_id)
            self._cancel_timer(sess)
            if sess._proc is not None:
                proc = sess._proc
                if proc.poll() is None:
                    self._terminate_process_tree(proc)
                    sess.exit_code = proc.returncode
                    sess.status = "stopped"
                    sess.updated_at = datetime.now(timezone.utc)
                else:
                    self._sync_process_state(sess)
                sess._proc = None
            return sess

    def close_session(self, session_id: str, owner_id: str) -> None:
        with self._manager_lock:
            self.stop_session(session_id, owner_id)
            sess = self._sessions.pop(session_id, None)
            if sess is not None:
                with sess._lock:
                    sess.stdout_buf = ""
                    sess.stderr_buf = ""
                    sess._proc = None
