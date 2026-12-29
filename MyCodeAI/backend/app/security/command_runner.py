import asyncio
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from backend.app.security.path_validator import PathValidator

logger = logging.getLogger(__name__)

ALLOWED_COMMANDS: Set[str] = {"pytest", "python", "git", "ls", "dir", "npm"}
BLOCKED_COMMANDS: Set[str] = {"rm", "del", "rmdir", "format", "shutdown", "mkfs", "dd"}
_DANGEROUS_ARG_TOKENS: tuple[str, ...] = (
    "&&",
    "||",
    "&",
    ";",
    "|",
    ">",
    ">>",
    "<",
    "$(",
    "`",
    "%",
    "^",
    "\n",
    "\r",
)
_MIN_TIMEOUT_SECONDS = 1
_MAX_TIMEOUT_SECONDS = 30
_MAX_STREAM_BYTES = 65_536
_STREAM_CHUNK_BYTES = 4_096
_TASKKILL_TIMEOUT_SECONDS = 5.0
_REAP_TIMEOUT_SECONDS = 2.0


class CommandExecutionError(Exception):
    """Raised when a command is blocked, unapproved, or fails safety checks."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass
class _UncertainProcessRecord:
    pid: int
    proc: asyncio.subprocess.Process
    pgid: Optional[int]
    recorded_at: float


_codex_gate_lock: Optional[asyncio.Lock] = None
_uncertain_processes: Dict[int, _UncertainProcessRecord] = {}
_recovery_in_progress: bool = False


def _get_gate_lock() -> asyncio.Lock:
    global _codex_gate_lock
    if _codex_gate_lock is None:
        _codex_gate_lock = asyncio.Lock()
    return _codex_gate_lock


def _validate_command_and_args(
    workspace_root: str | Path,
    args: List[str],
    *,
    approved: bool = False,
    timeout_seconds: int = 15,
) -> Tuple[PathValidator, Dict[str, str]]:
    if not isinstance(args, list) or not args or any(not isinstance(a, str) or a == "" for a in args):
        raise CommandExecutionError("Command arguments must be a non-empty list of non-empty strings.")

    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or not (_MIN_TIMEOUT_SECONDS <= timeout_seconds <= _MAX_TIMEOUT_SECONDS)
    ):
        raise CommandExecutionError(
            f"timeout_seconds must be an integer between {_MIN_TIMEOUT_SECONDS} and {_MAX_TIMEOUT_SECONDS}."
        )

    for arg in args:
        for tok in _DANGEROUS_ARG_TOKENS:
            if tok in arg:
                raise CommandExecutionError(f"Disallowed shell operator '{tok}' in command argument.")

    validator = PathValidator(workspace_root)
    executable = Path(args[0]).name.lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if executable.endswith(suffix):
            executable = executable[: -len(suffix)]
            break

    if executable in BLOCKED_COMMANDS:
        raise CommandExecutionError(f"Destructive command '{executable}' is blocked.")

    if executable not in ALLOWED_COMMANDS and not approved:
        raise CommandExecutionError(
            f"Command '{executable}' is not in the allowlist and requires explicit approval."
        )

    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
    }
    return validator, safe_env


def run_safe_command(
    workspace_root: str | Path,
    args: List[str],
    *,
    approved: bool = False,
    timeout_seconds: int = 15,
) -> CommandResult:
    """Execute a command inside a validated workspace with allowlist and timeout."""
    validator, safe_env = _validate_command_and_args(
        workspace_root,
        args,
        approved=approved,
        timeout_seconds=timeout_seconds,
    )
    proc = subprocess.run(
        args,
        cwd=str(validator.root),
        env=safe_env,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        shell=False,
    )
    return CommandResult(returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


async def _read_bounded_stream(
    stream: Optional[asyncio.StreamReader],
    max_bytes: int = _MAX_STREAM_BYTES,
) -> str:
    """Read stream concurrently until EOF, retaining at most max_bytes."""
    if stream is None:
        return ""
    buf = bytearray()
    while True:
        chunk = await stream.read(_STREAM_CHUNK_BYTES)
        if not chunk:
            break
        remaining = max_bytes - len(buf)
        if remaining > 0:
            buf.extend(chunk[:remaining])
    return bytes(buf).decode("utf-8", errors="replace")


async def _await_shielded_cleanup(coro) -> object:
    """Await cleanup coroutine while resisting repeated CancelledError."""
    task = asyncio.ensure_future(coro)
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError()
    return result


async def _terminate_windows_tree(proc: asyncio.subprocess.Process) -> str:
    """Terminate Windows process tree; return 'confirmed', 'direct_only', or 'failed'."""
    if proc.returncode is not None:
        return "direct_only"
    killer: Optional[asyncio.subprocess.Process] = None
    try:
        killer = await asyncio.create_subprocess_exec(
            "taskkill",
            "/F",
            "/T",
            "/PID",
            str(proc.pid),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        rc = await asyncio.wait_for(killer.wait(), timeout=_TASKKILL_TIMEOUT_SECONDS)
        try:
            await asyncio.wait_for(proc.wait(), timeout=_REAP_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass
        if rc == 0 and proc.returncode is not None:
            return "confirmed"
    except FileNotFoundError:
        logger.warning("taskkill unavailable during Codex subprocess cleanup (pid=%s)", proc.pid)
    except (asyncio.TimeoutError, Exception) as exc:
        logger.warning("taskkill failed or timed out for pid=%s: %s", proc.pid, exc)
        if killer is not None and killer.returncode is None:
            try:
                killer.kill()
                await asyncio.wait_for(killer.wait(), timeout=1.0)
            except Exception:
                pass

    if proc.returncode is None:
        try:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=_REAP_TIMEOUT_SECONDS)
            return "direct_only"
        except Exception:
            return "failed"
    return "direct_only"


async def _terminate_posix_group(proc: asyncio.subprocess.Process, pgid: Optional[int]) -> str:
    """Terminate POSIX process group; return 'confirmed', 'direct_only', or 'failed'."""
    group_confirmed = False
    if pgid is not None and pgid > 0 and pgid != os.getpgrp():
        try:
            os.killpg(pgid, signal.SIGKILL)
            group_confirmed = True
        except ProcessLookupError:
            group_confirmed = True
        except Exception as exc:
            logger.warning("os.killpg failed for pgid=%s: %s", pgid, exc)

    if proc.returncode is None:
        try:
            await asyncio.wait_for(proc.wait(), timeout=_REAP_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=_REAP_TIMEOUT_SECONDS)
            except Exception:
                return "failed"

    return "confirmed" if group_confirmed and proc.returncode is not None else "direct_only"


async def _cleanup_process_and_readers(
    proc: asyncio.subprocess.Process,
    pgid: Optional[int],
    stdout_task: asyncio.Task[str],
    stderr_task: asyncio.Task[str],
) -> str:
    """Settle reader tasks and terminate/reap subprocess."""
    for t in (stdout_task, stderr_task):
        if not t.done():
            t.cancel()
    await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

    if sys.platform == "win32":
        return await _terminate_windows_tree(proc)
    return await _terminate_posix_group(proc, pgid)


async def _check_and_recover_codex_gate() -> None:
    """Ensure no uncertain subprocesses block Codex command execution."""
    global _recovery_in_progress
    lock = _get_gate_lock()
    async with lock:
        if not _uncertain_processes:
            return
        if _recovery_in_progress:
            raise CommandExecutionError(
                "Codex command execution is temporarily unavailable pending subprocess cleanup."
            )
        _recovery_in_progress = True
        snapshot = list(_uncertain_processes.items())

    recovered_pids: List[int] = []
    try:
        for pid, rec in snapshot:
            if sys.platform != "win32" and rec.pgid is not None and rec.pgid > 0 and rec.pgid != os.getpgrp():
                try:
                    os.killpg(rec.pgid, signal.SIGKILL)
                except ProcessLookupError:
                    if rec.proc.returncode is not None:
                        recovered_pids.append(pid)
                except Exception:
                    pass
            elif rec.proc.returncode is None:
                try:
                    await asyncio.wait_for(rec.proc.wait(), timeout=0.2)
                except asyncio.TimeoutError:
                    pass
                if sys.platform == "win32":
                    outcome = await _terminate_windows_tree(rec.proc)
                    if outcome == "confirmed":
                        recovered_pids.append(pid)
    finally:
        async with lock:
            for pid in recovered_pids:
                _uncertain_processes.pop(pid, None)
            _recovery_in_progress = False
            still_blocked = bool(_uncertain_processes)

    if still_blocked:
        raise CommandExecutionError(
            "Codex command execution is temporarily unavailable pending subprocess cleanup."
        )


async def run_safe_command_async(
    workspace_root: str | Path,
    args: List[str],
    *,
    approved: bool = False,
    timeout_seconds: int = 15,
) -> CommandResult:
    """Asynchronously execute a command inside a validated workspace with bounded output and cleanup."""
    validator, safe_env = _validate_command_and_args(
        workspace_root,
        args,
        approved=approved,
        timeout_seconds=timeout_seconds,
    )
    await _check_and_recover_codex_gate()

    spawn_kwargs: dict = {
        "cwd": str(validator.root),
        "env": safe_env,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
    }
    if sys.platform == "win32":
        spawn_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        spawn_kwargs["start_new_session"] = True

    proc = await asyncio.create_subprocess_exec(*args, **spawn_kwargs)
    pgid: Optional[int] = proc.pid if sys.platform != "win32" else None

    stdout_task = asyncio.create_task(_read_bounded_stream(proc.stdout, _MAX_STREAM_BYTES))
    stderr_task = asyncio.create_task(_read_bounded_stream(proc.stderr, _MAX_STREAM_BYTES))

    try:
        stdout_text, stderr_text, _ = await asyncio.wait_for(
            asyncio.gather(stdout_task, stderr_task, proc.wait()),
            timeout=timeout_seconds,
        )
        return CommandResult(
            returncode=proc.returncode if proc.returncode is not None else 0,
            stdout=stdout_text,
            stderr=stderr_text,
        )
    except asyncio.TimeoutError as exc:
        outcome = await _await_shielded_cleanup(
            _cleanup_process_and_readers(proc, pgid, stdout_task, stderr_task)
        )
        if outcome != "confirmed":
            async with _get_gate_lock():
                _uncertain_processes[proc.pid] = _UncertainProcessRecord(
                    pid=proc.pid, proc=proc, pgid=pgid, recorded_at=time.monotonic()
                )
        raise CommandExecutionError(f"Command timed out after {timeout_seconds}s.") from exc
    except asyncio.CancelledError:
        outcome = "failed"
        try:
            outcome = str(
                await _await_shielded_cleanup(
                    _cleanup_process_and_readers(proc, pgid, stdout_task, stderr_task)
                )
            )
        finally:
            if outcome != "confirmed":
                async with _get_gate_lock():
                    _uncertain_processes[proc.pid] = _UncertainProcessRecord(
                        pid=proc.pid, proc=proc, pgid=pgid, recorded_at=time.monotonic()
                    )
        raise
    except Exception as exc:
        outcome = await _await_shielded_cleanup(
            _cleanup_process_and_readers(proc, pgid, stdout_task, stderr_task)
        )
        if outcome != "confirmed":
            async with _get_gate_lock():
                _uncertain_processes[proc.pid] = _UncertainProcessRecord(
                    pid=proc.pid, proc=proc, pgid=pgid, recorded_at=time.monotonic()
                )
        raise CommandExecutionError(f"Command execution failed: {exc}") from exc
