from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from backend.app.auth.security import create_access_token, decode_access_token
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import User
from backend.app.main import create_app


def _setup_or_login(client: TestClient, username: str = "tvuser", password: str = "StrongPass1!") -> str:
    from backend.app.auth.routes import _rate_limiter
    from backend.app.auth.security import hash_password

    _rate_limiter._attempts.clear()
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        if u is None:
            u = User(
                user_id=f"id-{username}",
                username=username,
                email=f"{username}@example.com",
                password_hash=hash_password(password),
                role="admin",
                is_active=True,
                token_version=1,
            )
            db.add(u)
        else:
            u.password_hash = hash_password(password)
            u.is_active = True
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert res.status_code == 200
    return res.json()["access_token"]


def test_sqlite_additive_migration_adds_token_version(tmp_path):
    from backend.app.database.connection import Base

    db_file = tmp_path / "legacy.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE users"))
        conn.execute(
            text(
                "CREATE TABLE users (user_id VARCHAR(64) PRIMARY KEY, username VARCHAR(128) UNIQUE NOT NULL, created_at DATETIME)"
            )
        )
        conn.execute(text("INSERT INTO users (user_id, username) VALUES ('u1', 'legacy_user')"))

    with patch("backend.app.database.connection.engine", eng):
        init_db()
        init_db()  # repeated call is safe

    with eng.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        assert "token_version" in cols
        row = conn.execute(text("SELECT username, token_version FROM users WHERE user_id = 'u1'")).fetchone()
        assert row == ("legacy_user", 1)


def test_jwt_token_version_validation_and_logout_revocation():
    app = create_app()
    settings = get_settings()
    client = TestClient(app, base_url="http://localhost")
    token1 = _setup_or_login(client)

    payload = decode_access_token(token1, settings)
    assert isinstance(payload.get("tv"), int)
    assert payload["tv"] >= 1

    # Missing, bool, string, negative tv -> 401
    for bad_tv in [None, True, "1", -1, 0]:
        bad_payload = {"sub": payload["sub"], "iat": payload["iat"], "exp": payload["exp"]}
        if bad_tv is not None:
            bad_payload["tv"] = bad_tv
        bad_tok = jwt.encode(bad_payload, settings.effective_jwt_secret(), algorithm=settings.jwt_algorithm)
        r = TestClient(app, base_url="http://localhost").get(
            "/api/auth/me", headers={"Authorization": f"Bearer {bad_tok}"}
        )
        assert r.status_code == 401

    # Logout increments token_version and invalidates old token
    csrf = client.cookies.get("csrf_token")
    r_logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r_logout.status_code == 200
    assert not client.cookies.get("access_token")

    # Old Bearer token is now rejected, and repeated logout with old token -> 401
    bearer_client = TestClient(app, base_url="http://localhost")
    assert bearer_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"}).status_code == 401
    assert bearer_client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token1}"}).status_code == 401

    # New login issues incremented version
    token2 = _setup_or_login(client)
    payload2 = decode_access_token(token2, settings)
    assert payload2["tv"] == payload["tv"] + 1


def test_password_change_revokes_old_tokens_and_issues_replacement_cookie():
    app = create_app()
    settings = get_settings()
    client = TestClient(app, base_url="http://localhost")
    old_token = _setup_or_login(client)
    old_tv = decode_access_token(old_token, settings)["tv"]
    csrf = client.cookies.get("csrf_token")

    # Rollback on DB commit failure does not increment version or issue replacement cookie
    with patch("sqlalchemy.orm.session.Session.commit", side_effect=RuntimeError("db fail")):
        r_fail = client.post(
            "/api/auth/change-password",
            json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert r_fail.status_code == 500
    assert client.get("/api/auth/me").status_code == 200

    # Valid password change increments version, invalidates old Bearer token, and sets replacement cookie
    r_ok = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    new_cookie_tok = client.cookies.get("access_token")
    assert new_cookie_tok
    assert decode_access_token(new_cookie_tok, settings)["tv"] == old_tv + 1

    bearer_client = TestClient(app, base_url="http://localhost")
    assert bearer_client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401

    # Restore password for idempotency
    r_restore = client.post(
        "/api/auth/change-password",
        json={"current_password": "NewStrongPass2!", "new_password": "StrongPass1!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_restore.status_code == 200
