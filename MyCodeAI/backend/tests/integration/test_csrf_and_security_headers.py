from fastapi.testclient import TestClient

from backend.app.main import create_app


def _setup_or_login(client: TestClient, username: str = "csrfuser", password: str = "StrongPass1!") -> str:
    from backend.app.auth.routes import _rate_limiter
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


def test_csrf_cookie_auth_enforced_on_post_patch_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'csrf1.db'}")
    app = create_app()
    client = TestClient(app, base_url="http://localhost")
    _setup_or_login(client)

    # 1. Cookie-authenticated POST without X-CSRF-Token -> 403
    r_post = client.post("/api/projects", json={"name": "P1", "root_path": str(tmp_path)})
    assert r_post.status_code == 403

    # 2. Cookie-authenticated PATCH without X-CSRF-Token -> 403
    r_patch = client.patch("/api/auth/me", json={"username": "csrfuser2"})
    assert r_patch.status_code == 403

    # 3. Cookie-authenticated DELETE without X-CSRF-Token -> 403
    r_del = client.delete("/api/conversations/nonexistent")
    assert r_del.status_code == 403

    # 4. Matching valid cookie/header -> request proceeds
    csrf = client.cookies.get("csrf_token")
    assert csrf
    r_ok = client.patch("/api/auth/me", json={"username": "csrfuser"}, headers={"X-CSRF-Token": csrf})
    assert r_ok.status_code == 200
    assert r_ok.json()["username"] == "csrfuser"

    # 5. Mismatched cookie/header -> 403
    r_mismatch = client.patch(
        "/api/auth/me",
        json={"username": "csrfuser3"},
        headers={"X-CSRF-Token": "wrong.token"},
    )
    assert r_mismatch.status_code == 403

    # 6. Forged signature -> 403
    nonce = csrf.split(".", 1)[0]
    forged = f"{nonce}.{'0' * 64}"
    client.cookies.set("csrf_token", forged)
    r_forged = client.patch("/api/auth/me", json={"username": "csrfuser3"}, headers={"X-CSRF-Token": forged})
    assert r_forged.status_code == 403

    # 7. Malformed token -> 403
    client.cookies.set("csrf_token", "malformed-no-dot")
    r_malformed = client.patch(
        "/api/auth/me",
        json={"username": "csrfuser3"},
        headers={"X-CSRF-Token": "malformed-no-dot"},
    )
    assert r_malformed.status_code == 403


def test_csrf_bearer_only_and_cookie_plus_bearer(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'csrf2.db'}")
    app = create_app()
    setup_client = TestClient(app, base_url="http://localhost")
    token = _setup_or_login(setup_client)

    # 8. Bearer-only request without CSRF token -> succeeds
    bearer_client = TestClient(app, base_url="http://localhost")
    r_bearer = bearer_client.patch(
        "/api/auth/me",
        json={"username": "csrfuser"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_bearer.status_code == 200
    assert r_bearer.json()["username"] == "csrfuser"

    # 9. Cookie + Bearer without X-CSRF-Token -> still requires CSRF because access_token cookie is present
    r_both = setup_client.patch(
        "/api/auth/me",
        json={"username": "should_fail"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_both.status_code == 403


def test_login_setup_origin_and_csrf_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'csrf3.db'}")
    app = create_app()
    client = TestClient(app, base_url="http://localhost")

    # 12. Setup with disallowed Origin -> 403
    r_bad_setup = client.post(
        "/api/auth/setup",
        json={"username": "eviluser", "password": "StrongPass1!"},
        headers={"Origin": "https://evil.example"},
    )
    assert r_bad_setup.status_code == 403

    # 13. Missing Origin remains compatible
    _setup_or_login(client, username="csrfuser")

    # 11. Login with disallowed Origin -> 403
    r_bad_login = client.post(
        "/api/auth/login",
        json={"username": "csrfuser", "password": "StrongPass1!"},
        headers={"Origin": "https://evil.example"},
    )
    assert r_bad_login.status_code == 403

    # 10. Login with allowed Origin succeeds
    r_ok_login = client.post(
        "/api/auth/login",
        json={"username": "csrfuser", "password": "StrongPass1!"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert r_ok_login.status_code == 200
    csrf1 = client.cookies.get("csrf_token")
    assert csrf1

    # 15. Status preserves an existing valid CSRF cookie
    r_status1 = client.get("/api/auth/status")
    assert r_status1.status_code == 200
    assert client.cookies.get("csrf_token") == csrf1

    # 16. Logout clears both cookies
    r_logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf1})
    assert r_logout.status_code == 200
    assert not client.cookies.get("access_token")
    assert not client.cookies.get("csrf_token")

    # 14. Status bootstraps a missing CSRF cookie
    r_status2 = client.get("/api/auth/status")
    assert r_status2.status_code == 200
    assert client.cookies.get("csrf_token")


def test_security_headers_http_and_https(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'csrf4.db'}")
    app = create_app()

    http_client = TestClient(app, base_url="http://localhost")
    r_http = http_client.get("/api/auth/status")
    assert r_http.headers["X-Content-Type-Options"] == "nosniff"
    assert r_http.headers["X-Frame-Options"] == "DENY"
    assert r_http.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert (
        r_http.headers["Permissions-Policy"]
        == "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=()"
    )
    assert r_http.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "Strict-Transport-Security" not in r_http.headers

    # Error responses also receive security headers
    r_err = http_client.patch("/api/auth/me", json={"username": "x"})
    assert r_err.status_code == 401
    assert r_err.headers["X-Content-Type-Options"] == "nosniff"
    assert r_err.headers["X-Frame-Options"] == "DENY"
    assert (
        r_err.headers["Permissions-Policy"]
        == "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=()"
    )

    # HSTS appears only for verified HTTPS
    https_client = TestClient(app, base_url="https://localhost")
    r_https = https_client.get("/api/auth/status")
    assert r_https.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
