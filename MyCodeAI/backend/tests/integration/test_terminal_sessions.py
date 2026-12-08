from pathlib import Path
import time

from fastapi.testclient import TestClient

from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import User
from backend.app.main import app


def _ensure_user(username: str) -> User:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(
                user_id=f"u-{username}",
                username=username,
                password_hash=hash_password("StrongPass123!"),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


def test_terminal_session_lifecycle_and_security(tmp_path: Path) -> None:
    alice = _ensure_user("term-alice")
    bob = _ensure_user("term-bob")
    settings = get_settings()
    alice_token = create_access_token(alice.user_id, settings)
    bob_token = create_access_token(bob.user_id, settings)

    ws = tmp_path / "term_repo"
    ws.mkdir()

    from backend.app.api.dependencies import get_project_manager
    from backend.app.projects.manager import ProjectManager

    app.dependency_overrides[get_project_manager] = lambda: ProjectManager(allowed_roots=[str(tmp_path)])
    client = TestClient(app)
    proj = client.post(
        "/api/projects",
        json={"name": "Term Repo", "workspace_path": str(ws)},
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    # Create session
    sess = client.post(
        "/api/terminal/sessions",
        json={"project_id": pid},
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert sess.status_code == 201
    sid = sess.json()["session_id"]

    # Bob cannot access Alice's session
    assert (
        client.get(
            f"/api/terminal/sessions/{sid}/output",
            headers={"Authorization": f"Bearer {bob_token}"},
        ).status_code
        == 404
    )

    # Dangerous commands rejected
    assert (
        client.post(
            f"/api/terminal/sessions/{sid}/run",
            json={"command": "python -V && rm -rf ."},
            headers={"Authorization": f"Bearer {alice_token}"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/terminal/sessions/{sid}/run",
            json={"command": "rm -rf ."},
            headers={"Authorization": f"Bearer {alice_token}"},
        ).status_code
        == 403
    )

    # Valid command execution + incremental output
    run_res = client.post(
        f"/api/terminal/sessions/{sid}/run",
        json={"command": "python -V"},
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert run_res.status_code == 200
    time.sleep(0.3)
    out = client.get(
        f"/api/terminal/sessions/{sid}/output",
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert out.status_code == 200
    assert out.json()["status"] in ("completed", "running")

    # Delete session
    del_res = client.delete(
        f"/api/terminal/sessions/{sid}",
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert del_res.status_code == 204
