import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.app.terminal.session_manager import (
    TerminalLimitError,
    TerminalNotFoundError,
    TerminalSessionManager,
)


class _FakeProjectManager:
    def __init__(self, root_path: str) -> None:
        self._root = root_path

    def get_project(self, project_id: str, owner_id: str):
        return SimpleNamespace(project_id=project_id, owner_id=owner_id, workspace_path=self._root)


def test_timeout_termination(tmp_path) -> None:
    script = tmp_path / "sleep_long.py"
    script.write_text("import time\ntime.sleep(10)\n", encoding="utf-8")
    mgr = TerminalSessionManager(
        default_timeout_seconds=1,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    sess = mgr.create_session("u1", "p1")
    mgr.run_command(sess.session_id, "u1", f"python {script.name}")
    time.sleep(1.5)
    out = mgr.get_output(sess.session_id, "u1")
    assert out["status"] == "timed_out"


def test_process_tree_termination(tmp_path) -> None:
    script = tmp_path / "spawn_child.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time\\ntime.sleep(30)'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    mgr = TerminalSessionManager(
        default_timeout_seconds=15,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    sess = mgr.create_session("u1", "p1")
    mgr.run_command(sess.session_id, "u1", f"python {script.name}")
    time.sleep(0.4)
    stopped = mgr.stop_session(sess.session_id, "u1")
    assert stopped.status == "stopped"
    assert stopped._proc is None


def test_simultaneous_session_creation_respects_limit(tmp_path) -> None:
    mgr = TerminalSessionManager(
        max_sessions_per_user=2,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    results = []
    errors = []
    lock = threading.Lock()

    def _create():
        try:
            s = mgr.create_session("u1", "p1")
            with lock:
                results.append(s.session_id)
        except TerminalLimitError as exc:
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=_create) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 2
    assert len(errors) == 4


def test_global_active_process_limit(tmp_path) -> None:
    script = tmp_path / "sleep_short.py"
    script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    mgr = TerminalSessionManager(
        max_sessions_per_user=3,
        max_total_active_processes=1,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    s1 = mgr.create_session("u1", "p1")
    s2 = mgr.create_session("u2", "p1")
    mgr.run_command(s1.session_id, "u1", f"python {script.name}")
    with pytest.raises(TerminalLimitError):
        mgr.run_command(s2.session_id, "u2", f"python {script.name}")
    mgr.stop_session(s1.session_id, "u1")


def test_session_expiration_skips_active_and_cleans_completed(tmp_path) -> None:
    script = tmp_path / "sleep_active.py"
    script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    mgr = TerminalSessionManager(
        session_ttl_seconds=10,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    s_done = mgr.create_session("u1", "p1")
    s_done.status = "completed"
    s_done.stdout_buf = "old output"

    s_active = mgr.create_session("u1", "p1")
    mgr.run_command(s_active.session_id, "u1", f"python {script.name}")
    s_done.updated_at = datetime.now(timezone.utc) - timedelta(seconds=30)
    s_active.updated_at = datetime.now(timezone.utc) - timedelta(seconds=30)

    removed = mgr.cleanup_expired_sessions()
    assert removed == 1
    with pytest.raises(TerminalNotFoundError):
        mgr.get_session(s_done.session_id, "u1")
    assert mgr.get_session(s_active.session_id, "u1").status == "running"
    mgr.stop_session(s_active.session_id, "u1")


def test_output_truncation_and_incremental_offsets(tmp_path) -> None:
    script = tmp_path / "big_output.py"
    script.write_text("print('A' * 15, flush=True)\nprint('B' * 15, flush=True)\n", encoding="utf-8")
    mgr = TerminalSessionManager(
        max_output_chars=20,
        project_manager=_FakeProjectManager(str(tmp_path)),
    )
    sess = mgr.create_session("u1", "p1")
    mgr.run_command(sess.session_id, "u1", f"python {script.name}")
    time.sleep(0.4)
    first = mgr.get_output(sess.session_id, "u1", stdout_offset=0)
    assert len(first["stdout"]) <= 20
    off1 = first["stdout_offset"]
    assert off1 > 20

    # Subsequent poll with previous offset should return empty string, not stale data
    second = mgr.get_output(sess.session_id, "u1", stdout_offset=off1)
    assert second["stdout"] == ""
    assert second["stdout_offset"] == off1


def test_cross_user_stop_and_output_denied(tmp_path) -> None:
    mgr = TerminalSessionManager(project_manager=_FakeProjectManager(str(tmp_path)))
    sess = mgr.create_session("owner1", "p1")
    with pytest.raises(TerminalNotFoundError):
        mgr.get_output(sess.session_id, "other_user")
    with pytest.raises(TerminalNotFoundError):
        mgr.stop_session(sess.session_id, "other_user")



@pytest.mark.parametrize("bad_token", ["&", "%", "^", "!"])
def test_dangerous_windows_tokens_rejected(tmp_path, monkeypatch, bad_token: str) -> None:
    from backend.app.terminal.session_manager import TerminalSecurityError

    monkeypatch.setattr("backend.app.security.arg_filter.sys.platform", "win32")
    monkeypatch.setattr("backend.app.terminal.session_manager.shutil.which", lambda _cmd: r"C:\tools\npm.CMD")
    mgr = TerminalSessionManager(project_manager=_FakeProjectManager(str(tmp_path)))
    sess = mgr.create_session("u1", "p1")
    with pytest.raises(TerminalSecurityError, match="Disallowed shell operator"):
        mgr._validate_command(f"npm run a{bad_token}b", sess.working_directory)
        mgr.run_command(sess.session_id, "u1", f"python --version {bad_token} echo hi")
