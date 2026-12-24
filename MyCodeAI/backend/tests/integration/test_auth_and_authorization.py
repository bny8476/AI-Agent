from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import User
from backend.app.main import app


def _ensure_user(username: str, password: str) -> User:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(
                user_id=f"u-{username}",
                username=username,
                password_hash=hash_password(password),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


def test_protected_endpoints_require_auth() -> None:
    client = TestClient(app)
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/api/codex", json={"message": "hi"}).status_code == 401
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/conversations").status_code == 401
    assert client.get("/api/health").status_code == 200


def test_login_success_and_wrong_password() -> None:
    _ensure_user("alice", "StrongPass123!")
    client = TestClient(app)

    bad = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401

    ok = client.post("/api/auth/login", json={"username": "alice", "password": "StrongPass123!"})
    assert ok.status_code == 200
    data = ok.json()
    assert "access_token" in data
    assert "password_hash" not in data["user"]


def test_invalid_and_expired_token_rejected() -> None:
    user = _ensure_user("bob", "StrongPass123!")
    settings = get_settings()
    client = TestClient(app)

    bad = client.get("/api/conversations", headers={"Authorization": "Bearer invalid.token.here"})
    assert bad.status_code == 401

    expired = create_access_token(user.user_id, settings, expires_delta=timedelta(seconds=-5))
    exp_res = client.get("/api/conversations", headers={"Authorization": f"Bearer {expired}"})
    assert exp_res.status_code == 401


def test_user_cannot_access_another_users_conversation() -> None:
    alice = _ensure_user("alice", "StrongPass123!")
    bob = _ensure_user("bob", "StrongPass123!")
    settings = get_settings()
    alice_token = create_access_token(alice.user_id, settings)
    bob_token = create_access_token(bob.user_id, settings)

    client = TestClient(app)
    created = client.post(
        "/api/conversations",
        json={"title": "Alice Private", "mode": "chat"},
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert created.status_code == 201
    conv_id = created.json()["conversation_id"]

    # Bob cannot read Alice's conversation
    bob_get = client.get(
        f"/api/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert bob_get.status_code == 404

    # Alice can read her own conversation
    alice_get = client.get(
        f"/api/conversations/{conv_id}",
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert alice_get.status_code == 200



def test_auth_status_setup_token_required(monkeypatch) -> None:
    from backend.app.database.connection import SessionLocal
    from backend.app.database.models import User

    with SessionLocal() as db:
        db.query(User).delete()
        db.commit()

    client = TestClient(app)
    monkeypatch.setenv("SETUP_TOKEN", "test-setup-token-value")
    get_settings.cache_clear()
    try:
        r = client.get("/api/auth/status")
        assert r.status_code == 200
        body = r.json()
        assert body["needs_setup"] is True
        assert body["setup_token_required"] is True
        assert "test-setup-token-value" not in str(body)
    finally:
        monkeypatch.delenv("SETUP_TOKEN", raising=False)
        get_settings.cache_clear()
