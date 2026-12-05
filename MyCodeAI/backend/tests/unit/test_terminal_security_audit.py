import os
import time
from types import SimpleNamespace

import pytest

from backend.app.terminal.session_manager import (
    TerminalLimitError,
    TerminalSecurityError,
    TerminalSessionManager,
)


class _FakeProjectManager:
    def __init__(self, root_path: str) -> None:
        self._root = root_path

    def get_project(self, project_id: str, owner_id: str):
        return SimpleNamespace(project_id=project_id, owner_id=owner_id, workspace_path=self._root)


@pytest.mark.parametrize(
    "cmd",
    [
        'python -c "import os; print(os.environ)"',
        "npm exec evil",
        "npm publish",
        "npm config list",
        "git config --list",
        "git credential fill",
        "git push origin main",
        "git -c core.sshCommand=evil status",
        r"C:\Windows\System32\cmd.exe /c dir",
        "cmd /c dir",
        "powershell -Command Get-Process",
        "pwsh -c ls",
        r"python C:\Windows\System32\drivers\etc\hosts",
    ],
)
def test_dangerous_commands_and_arguments_rejected(tmp_path, cmd: str) -> None:
    mgr = TerminalSessionManager(project_manager=_FakeProjectManager(str(tmp_path)))
    sess = mgr.create_session("u1", "p1")
    with pytest.raises(TerminalSecurityError):
        mgr.run_command(sess.session_id, "u1", cmd)


def test_secret_env_not_exposed_to_child_process(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "super-secret-value-12345")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost/db")
    script = tmp_path / "check_env.py"
    script.write_text(
        "import os\n"
        "print('JWT=' + os.environ.get('JWT_SECRET', 'MISSING'))\n"
        "print('DB=' + os.environ.get('DATABASE_URL', 'MISSING'))\n",
        encoding="utf-8",
    )
    mgr = TerminalSessionManager(project_manager=_FakeProjectManager(str(tmp_path)))
    sess = mgr.create_session("u1", "p1")
    mgr.run_command(sess.session_id, "u1", f"python {script.name}")
    time.sleep(0.4)
    out = mgr.get_output(sess.session_id, "u1")
    assert "JWT=MISSING" in out["stdout"]
    assert "DB=MISSING" in out["stdout"]
    assert "super-secret-value-12345" not in out["stdout"]


def test_stopped_session_rejects_new_commands(tmp_path) -> None:
    script = tmp_path / "sleep_s.py"
    script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    mgr = TerminalSessionManager(project_manager=_FakeProjectManager(str(tmp_path)))
    sess = mgr.create_session("u1", "p1")
    mgr.run_command(sess.session_id, "u1", f"python {script.name}")
    mgr.stop_session(sess.session_id, "u1")
    with pytest.raises(TerminalLimitError):
        mgr.run_command(sess.session_id, "u1", "git status")
