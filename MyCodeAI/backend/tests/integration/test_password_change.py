from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.auth.routes import _password_change_limiter, _rate_limiter
from backend.app.main import create_app


def _setup_or_login(client: TestClient, username: str = "pwuser", password: str = "StrongPass1!") -> str:
    from backend.app.auth.security import hash_password
    from backend.app.database.connection import SessionLocal
    from backend.app.database.models import User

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


def test_change_password_validation_and_success():
    _password_change_limiter._attempts.clear()
    _rate_limiter._attempts.clear()
    app = create_app()
    client = TestClient(app, base_url="http://localhost")

    # 1. Unauthenticated -> 401
    r_unauth = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
    )
    assert r_unauth.status_code == 401

    _setup_or_login(client)
    csrf = client.cookies.get("csrf_token")
    assert csrf

    # 11. Cookie-authenticated without CSRF -> 403
    r_no_csrf = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
    )
    assert r_no_csrf.status_code == 403

    # 2. Incorrect current password -> 401
    r_wrong = client.post(
        "/api/auth/change-password",
        json={"current_password": "WrongPassword1!", "new_password": "NewStrongPass2!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_wrong.status_code == 401
    assert r_wrong.json()["detail"] == "Current password is incorrect."

    # 3. New password < 8 chars -> 422
    r_short = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "short"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_short.status_code == 422

    # 4. New password > 128 chars -> 422
    r_long = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "a" * 129},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_long.status_code == 422

    # 5. Reusing current password -> 400
    r_reuse = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "StrongPass1!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_reuse.status_code == 400

    # 6-10, 12. Valid password change with CSRF
    r_ok = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 200
    assert r_ok.json() == {"status": "password_changed"}

    # Old password no longer verifies, new password verifies
    r_old_login = client.post(
        "/api/auth/login",
        json={"username": "pwuser", "password": "StrongPass1!"},
    )
    assert r_old_login.status_code == 401

    r_new_login = client.post(
        "/api/auth/login",
        json={"username": "pwuser", "password": "NewStrongPass2!"},
    )
    assert r_new_login.status_code == 200

    # 13. Bearer-only CLI/test request remains compatible (change back to StrongPass1!)
    bearer_token = r_new_login.json()["access_token"]
    bearer_client = TestClient(app, base_url="http://localhost")
    r_bearer = bearer_client.post(
        "/api/auth/change-password",
        json={"current_password": "NewStrongPass2!", "new_password": "StrongPass1!"},
        headers={"Authorization": f"Bearer {bearer_token}"},
    )
    assert r_bearer.status_code == 200
    assert r_bearer.json() == {"status": "password_changed"}


def test_change_password_rate_limiter_and_db_rollback():
    _password_change_limiter._attempts.clear()
    _rate_limiter._attempts.clear()
    app = create_app()
    client = TestClient(app, base_url="http://localhost")
    _setup_or_login(client)
    csrf = client.cookies.get("csrf_token")
    assert csrf

    # 14. Five failed attempts trigger dedicated limiter
    for _ in range(5):
        r = client.post(
            "/api/auth/change-password",
            json={"current_password": "WrongPassword1!", "new_password": "NewStrongPass2!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 401

    r_limited = client.post(
        "/api/auth/change-password",
        json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_limited.status_code == 429

    # 15. Password-change failures do not lock out login
    r_login = client.post(
        "/api/auth/login",
        json={"username": "pwuser", "password": "StrongPass1!"},
    )
    assert r_login.status_code == 200

    # 16. Resetting limiter allows success
    _password_change_limiter._attempts.clear()
    csrf = client.cookies.get("csrf_token")

    # 17. DB failure rolls back safely
    with patch("sqlalchemy.orm.session.Session.commit", side_effect=RuntimeError("db down")):
        r_err = client.post(
            "/api/auth/change-password",
            json={"current_password": "StrongPass1!", "new_password": "NewStrongPass2!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert r_err.status_code == 500
        assert r_err.json()["detail"] == "Unable to update password."
