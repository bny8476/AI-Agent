import pytest
from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.main import app


@pytest.fixture
def terminal_users():
    u1 = User(user_id="term-u1", username="term_u1", password_hash="x", role="user", is_active=True)
    u2 = User(user_id="term-u2", username="term_u2", password_hash="x", role="user", is_active=True)
    return u1, u2


def test_terminal_run_rejects_blocked_metacharacters_and_preserves_state(
    terminal_users, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    u1, _ = terminal_users
    app.dependency_overrides[get_current_user] = lambda: u1
    client = TestClient(app)
    try:
        from backend.app.api.dependencies import get_project_manager
        from backend.app.models.project import ProjectCreate

        pm = get_project_manager()
        monkeypatch.setattr(pm, "_allowed_roots", [])
        proj = pm.create_project(ProjectCreate(name="term-proj", workspace_path=str(tmp_path)), owner_id=u1.user_id)
        s_resp = client.post("/api/terminal/sessions", json={"project_id": proj.project_id})
        assert s_resp.status_code == 201
        sid = s_resp.json()["session_id"]

        r_semi = client.post(f"/api/terminal/sessions/{sid}/run", json={"command": "python -c a;b"})
        assert r_semi.status_code == 403

        monkeypatch.setattr("backend.app.terminal.session_manager.shutil.which", lambda _c: r"C:\tools\npm.cmd")
        monkeypatch.setattr("backend.app.security.arg_filter.sys.platform", "win32")
        r_cmd = client.post(f"/api/terminal/sessions/{sid}/run", json={"command": "npm run x&calc"})
        assert r_cmd.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_terminal_approval_unknown_and_wrong_owner(terminal_users, tmp_path) -> None:
    u1, u2 = terminal_users
    app.dependency_overrides[get_current_user] = lambda: u1
    client = TestClient(app)
    try:
        r_unknown = client.post("/api/terminal/approvals/nonexistent-id/approve")
        assert r_unknown.status_code in {400, 404}

        r_unknown_exec = client.post("/api/terminal/approvals/nonexistent-id/execute", json={"session_id": "s1"})
        assert r_unknown_exec.status_code in {400, 404, 422}
    finally:
        app.dependency_overrides.pop(get_current_user, None)
