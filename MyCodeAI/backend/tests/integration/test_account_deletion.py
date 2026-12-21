from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from backend.app.auth.routes import _rate_limiter
from backend.app.auth.security import hash_password
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import Conversation, Message, Project, User
from backend.app.main import create_app


def _ensure_user_and_login(client: TestClient, username: str, password: str = "StrongPass1!") -> tuple[str, str]:
    _rate_limiter._attempts.clear()
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        uid = f"id-{username}"
        if u is None:
            u = User(
                user_id=uid,
                username=username,
                email=f"{username}@example.com",
                password_hash=hash_password(password),
                role="user",
                is_active=True,
                token_version=1,
            )
            db.add(u)
        else:
            uid = u.user_id
            u.password_hash = hash_password(password)
            u.is_active = True
            u.deletion_requested_at = None
        db.commit()
    finally:
        db.close()

    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return uid, res.json()["access_token"]


def test_tombstone_migration_is_repeatable(tmp_path):
    from backend.app.database.connection import Base

    db_file = tmp_path / "tombstone.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE users"))
        conn.execute(
            text(
                "CREATE TABLE users (user_id VARCHAR(64) PRIMARY KEY, username VARCHAR(128) UNIQUE NOT NULL, token_version INTEGER DEFAULT 1 NOT NULL)"
            )
        )
        conn.execute(text("INSERT INTO users (user_id, username) VALUES ('u1', 'legacy')"))

    with patch("backend.app.database.connection.engine", eng):
        init_db()
        init_db()

    with eng.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        assert "deletion_requested_at" in cols
        row = conn.execute(text("SELECT deletion_requested_at FROM users WHERE user_id = 'u1'")).fetchone()
        assert row == (None,)


def test_delete_account_validation_and_complete_cleanup():
    app = create_app()
    client = TestClient(app, base_url="http://localhost")
    uid, token = _ensure_user_and_login(client, "deluser1")
    other_uid, _ = _ensure_user_and_login(TestClient(app, base_url="http://localhost"), "otheruser1")
    csrf = client.cookies.get("csrf_token")

    # Seed SQLite rows for target user and other user
    db = SessionLocal()
    try:
        db.add(Project(project_id="p-del", user_id=uid, name="DelProj", workspace_path="C:/tmp/del"))
        db.add(Project(project_id="p-other", user_id=other_uid, name="OtherProj", workspace_path="C:/tmp/other"))
        db.add(Conversation(conversation_id="c-del", user_id=uid, title="DelConv"))
        db.add(Message(message_id="m-del", conversation_id="c-del", role="user", content="hi"))
        db.commit()
    finally:
        db.close()

    # Wrong password -> 401
    r_wrong = client.request(
        "DELETE",
        "/api/auth/me",
        json={"current_password": "WrongPassword1!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_wrong.status_code == 401

    # Missing CSRF -> 403
    r_no_csrf = client.request("DELETE", "/api/auth/me", json={"current_password": "StrongPass1!"})
    assert r_no_csrf.status_code == 403

    # Valid deletion
    mock_vs = MagicMock()
    mock_vs.list_record_ids.return_value = ["vec-1"]
    with patch("backend.app.rag.vector_store.VectorStore", return_value=mock_vs):
        r_ok = client.request(
            "DELETE",
            "/api/auth/me",
            json={"current_password": "StrongPass1!"},
            headers={"X-CSRF-Token": csrf},
        )
    assert r_ok.status_code == 200
    assert r_ok.json() == {"status": "account_deleted"}
    assert not client.cookies.get("access_token")
    assert not client.cookies.get("csrf_token")

    # Old Bearer token rejected
    assert (
        TestClient(app, base_url="http://localhost")
        .get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        .status_code
        == 401
    )

    # Target SQLite rows removed, other user's rows preserved
    db = SessionLocal()
    try:
        assert db.query(User).filter(User.user_id == uid).first() is None
        assert db.query(Project).filter(Project.user_id == uid).first() is None
        assert db.query(Conversation).filter(Conversation.user_id == uid).first() is None
        assert db.query(Message).filter(Message.conversation_id == "c-del").first() is None
        assert db.query(User).filter(User.user_id == other_uid).first() is not None
        assert db.query(Project).filter(Project.user_id == other_uid).first() is not None
    finally:
        db.close()


def test_delete_account_pending_and_startup_recovery():
    app = create_app()
    client = TestClient(app, base_url="http://localhost")
    uid, _ = _ensure_user_and_login(client, "deluser2")
    csrf = client.cookies.get("csrf_token")

    # Simulate ChromaDB unavailable during deletion -> 202 deletion_pending, user row retained & inactive
    with patch("backend.app.rag.vector_store.VectorStore", side_effect=RuntimeError("chroma down")):
        r_pend = client.request(
            "DELETE",
            "/api/auth/me",
            json={"current_password": "StrongPass1!"},
            headers={"X-CSRF-Token": csrf},
        )
    assert r_pend.status_code == 202
    assert r_pend.json()["status"] == "deletion_pending"

    db = SessionLocal()
    try:
        u = db.query(User).filter(User.user_id == uid).first()
        assert u is not None
        assert u.is_active is False
        assert u.deletion_requested_at is not None
    finally:
        db.close()

    # Startup recovery completes cleanup when ChromaDB recovers
    mock_vs = MagicMock()
    mock_vs.list_record_ids.return_value = []
    with patch("backend.app.rag.vector_store.VectorStore", return_value=mock_vs):
        create_app()

    db = SessionLocal()
    try:
        assert db.query(User).filter(User.user_id == uid).first() is None
    finally:
        db.close()
