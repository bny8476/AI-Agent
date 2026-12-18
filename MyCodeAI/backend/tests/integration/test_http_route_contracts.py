import re
import uuid
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.main import create_app


PUBLIC_ROUTE_PREFIXES = (
    "/health",
    "/api/health",
    "/api/auth/",
    "/docs",
    "/openapi.json",
    "/redoc",
)


def _iter_api_routes(app):
    routes = []
    schema = app.openapi()
    for path, methods in schema.get("paths", {}).items():
        for method in methods.keys():
            m = method.upper()
            if m not in ("HEAD", "OPTIONS", "PARAMETERS"):
                routes.append((m, path))
    return sorted(set(routes))


def _is_public(path: str) -> bool:
    return any(path == p or path.startswith(p) for p in PUBLIC_ROUTE_PREFIXES)


def _fill_path_params(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "nonexistent-id-123", path)


@pytest.fixture(scope="module")
def route_app():
    from backend.app.config.settings import get_settings
    s = get_settings()
    orig_hosts = s.allowed_hosts
    s.allowed_hosts = "localhost,127.0.0.1,[::1],testserver"
    try:
        yield create_app()
    finally:
        s.allowed_hosts = orig_hosts


def test_route_coverage_inventory_not_empty(route_app):
    routes = _iter_api_routes(route_app)
    assert len(routes) > 20, f"Expected >20 API routes, found {len(routes)}"
    protected = [(m, p) for m, p in routes if not _is_public(p)]
    assert len(protected) > 15


def test_protected_routes_require_auth_401(route_app):
    routes = _iter_api_routes(route_app)
    protected = [(m, p) for m, p in routes if not _is_public(p)]
    client = TestClient(route_app, raise_server_exceptions=False)

    failures = []
    for method, path in protected:
        url = _fill_path_params(path)
        res = client.request(method, url, json={})
        if res.status_code not in (401, 403):
            failures.append(f"{method} {path} -> {res.status_code}")

    assert not failures, "Protected routes did not return 401/403 without auth:\n" + "\n".join(failures)


def test_ownership_user_a_vs_user_b(route_app):
    user_a = User(user_id=f"user-a-{uuid.uuid4().hex[:8]}", username="user_a", password_hash="x", role="user")
    user_b = User(user_id=f"user-b-{uuid.uuid4().hex[:8]}", username="user_b", password_hash="x", role="user")

    active_user = {"current": user_a}
    route_app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        client = TestClient(route_app, raise_server_exceptions=False)

        # Create conversation as User A
        conv_res = client.post("/api/conversations", json={"title": "A Secret", "mode": "chatgpt"})
        assert conv_res.status_code in (200, 201), conv_res.text
        conv_data = conv_res.json()
        conv_id = conv_data.get("conversation_id") or conv_data.get("id")
        assert conv_id, f"Missing conversation_id in {conv_data}"

        # Switch to User B and verify User B cannot read, rename, or delete User A's conversation
        active_user["current"] = user_b
        for method, url in [
            ("GET", f"/api/conversations/{conv_id}"),
            ("PATCH", f"/api/conversations/{conv_id}"),
            ("DELETE", f"/api/conversations/{conv_id}"),
        ]:
            res = client.request(method, url, json={"title": "Hijacked"})
            assert res.status_code in (403, 404), f"{method} {url} leaked to User B: {res.status_code}"
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


def test_trusted_host_rejects_evil_host_400(route_app):
    client = TestClient(route_app, raise_server_exceptions=False)
    res = client.get("/api/health", headers={"Host": "evil.com"})
    assert res.status_code == 400


def test_effective_jwt_secret_validation():
    from backend.app.config.settings import Settings

    # Missing secret raises
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="", allow_insecure_dev_jwt=False).effective_jwt_secret()

    # Short secret raises
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="too-short", allow_insecure_dev_jwt=False).effective_jwt_secret()

    # Valid >=32 char secret succeeds
    valid = "a" * 32
    assert Settings(jwt_secret=valid, allow_insecure_dev_jwt=False).effective_jwt_secret() == valid

    # ALLOW_INSECURE_DEV_JWT=true allows fallback in dev
    dev_secret = Settings(jwt_secret="", allow_insecure_dev_jwt=True).effective_jwt_secret()
    assert len(dev_secret) >= 32


def test_error_shape_never_returns_500(route_app):
    user_a = User(user_id=f"user-err-{uuid.uuid4().hex[:8]}", username="user_err", password_hash="x", role="user")
    route_app.dependency_overrides[get_current_user] = lambda: user_a
    try:
        client = TestClient(route_app, raise_server_exceptions=False)
        for method, url in [
            ("GET", "/api/conversations/nonexistent-id-123"),
            ("DELETE", "/api/conversations/nonexistent-id-123"),
            ("POST", "/api/codex/diff/nonexistent-id-123/apply"),
            ("POST", "/api/codex/diff/nonexistent-id-123/rollback"),
            ("GET", "/api/terminal/workspace-status/nonexistent-token-123"),
        ]:
            res = client.request(method, url, json={})
            assert res.status_code in (400, 401, 403, 404, 422, 429), (
                f"{method} {url} returned unexpected {res.status_code}: {res.text}"
            )
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


def test_trusted_host_rejects_evil_host_400(route_app):
    client = TestClient(route_app, raise_server_exceptions=False)
    res = client.get("/api/health", headers={"Host": "evil.com"})
    assert res.status_code == 400


def test_effective_jwt_secret_validation():
    from backend.app.config.settings import Settings

    # Missing secret raises
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="", allow_insecure_dev_jwt=False).effective_jwt_secret()

    # Short secret raises
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="too-short", allow_insecure_dev_jwt=False).effective_jwt_secret()

    # Valid >=32 char secret succeeds
    valid = "a" * 32
    assert Settings(jwt_secret=valid, allow_insecure_dev_jwt=False).effective_jwt_secret() == valid

    # ALLOW_INSECURE_DEV_JWT=true allows fallback in dev
    dev_secret = Settings(jwt_secret="", allow_insecure_dev_jwt=True).effective_jwt_secret()
    assert len(dev_secret) >= 32
