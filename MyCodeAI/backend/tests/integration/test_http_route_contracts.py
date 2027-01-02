import re
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import Settings, get_settings
from backend.app.database.models import User
from backend.app.main import create_app

# Legitimate public / auth bootstrap endpoints excluded from 401-without-token checks
PUBLIC_ALLOWLIST = {
    ("GET", "/api/health"),       # Liveness probe
    ("POST", "/api/auth/login"),   # Public login
    ("POST", "/api/auth/logout"),  # Public logout
    ("GET", "/api/auth/me"),       # Session check
    ("PATCH", "/api/auth/me"),     # Profile update (test_profile_edit.py)
    ("POST", "/api/auth/change-password"),
    ("DELETE", "/api/auth/me"),
    ("POST", "/api/auth/setup"),   # First-run setup
    ("GET", "/api/health"),
    ("GET", "/api/ready"),
    ("GET", "/api/auth/status"),   # Auth status probe
}

# Explicit inventory of all 50 protected OpenAPI routes covered by this contract suite
COVERED_PROTECTED_ROUTES = {
    ("GET", "/api/admin/users"),
    ("POST", "/api/admin/users/{user_id}/status"),
    ("POST", "/api/admin/rag/reconcile"),
    ("GET", "/api/admin/diagnostics/overview"),
    ("GET", "/api/admin/audit-events"),
    ("GET", "/api/admin/audit-events/integrity"),
    ("GET", "/api/admin/diagnostics/resources"),
    ("GET", "/api/admin/diagnostics/storage"),
    ("POST", "/api/chat"),
    ("POST", "/api/chat/stream"),
    ("POST", "/api/codex"),
    ("POST", "/api/codex/agent"),
    ("POST", "/api/codex/apply-edit"),
    ("POST", "/api/codex/diff/propose"),
    ("GET", "/api/codex/diff/{proposal_id}"),
    ("POST", "/api/codex/diff/{proposal_id}/apply"),
    ("POST", "/api/codex/diff/{snapshot_id}/rollback"),
    ("GET", "/api/codex/discover-tests/{project_id}"),
    ("POST", "/api/codex/propose-edit"),
    ("POST", "/api/codex/run-tests"),
    ("GET", "/api/conversations"),
    ("POST", "/api/conversations"),
    ("DELETE", "/api/conversations/{conversation_id}"),
    ("GET", "/api/conversations/{conversation_id}"),
    ("PATCH", "/api/conversations/{conversation_id}"),
    ("GET", "/api/conversations/{conversation_id}/messages"),
    ("POST", "/api/conversations/{conversation_id}/messages"),
    ("PATCH", "/api/conversations/{conversation_id}/messages/{message_id}"),
    ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/branches/{branch_index}/select"),
    ("PATCH", "/api/conversations/{conversation_id}/messages/{message_id}/feedback"),
    ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/regenerate"),
    ("GET", "/api/projects"),
    ("POST", "/api/projects"),
    ("GET", "/api/projects/{project_id}"),
    ("GET", "/api/projects/{project_id}/file"),
    ("GET", "/api/projects/{project_id}/files"),
    ("GET", "/api/projects/{project_id}/languages"),
    ("GET", "/api/rag/documents"),
    ("POST", "/api/rag/documents"),
    ("POST", "/api/rag/documents/search"),
    ("DELETE", "/api/rag/documents/{document_id}"),
    ("POST", "/api/rag/projects/{project_id}/index"),
    ("POST", "/api/rag/projects/{project_id}/search"),
    ("POST", "/api/rag/search"),
    ("POST", "/api/search"),
    ("POST", "/api/terminal/approvals"),
    ("POST", "/api/terminal/approvals/{approval_id}/approve"),
    ("POST", "/api/terminal/approvals/{approval_id}/execute"),
    ("POST", "/api/terminal/approvals/{approval_id}/reject"),
    ("POST", "/api/terminal/open-explorer"),
    ("POST", "/api/terminal/pick-folder"),
    ("GET", "/api/terminal/sessions"),
    ("POST", "/api/terminal/sessions"),
    ("DELETE", "/api/terminal/sessions/{session_id}"),
    ("GET", "/api/terminal/sessions/{session_id}/output"),
    ("POST", "/api/terminal/sessions/{session_id}/run"),
    ("POST", "/api/terminal/sessions/{session_id}/stop"),
    ("GET", "/api/terminal/workspace-status/{workspace_token}"),
}


def _iter_api_routes(app):
    routes = set()
    schema = app.openapi()
    for path, methods in schema.get("paths", {}).items():
        for method in methods.keys():
            m = method.upper()
            if m not in ("HEAD", "OPTIONS", "PARAMETERS"):
                routes.add((m, path))
    return routes


def _fill_path_params(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "nonexistent-id-123", path)


@pytest.fixture(scope="module")
def route_app():
    s = get_settings()
    orig_hosts = s.allowed_hosts
    s.allowed_hosts = "localhost,127.0.0.1,[::1],testserver"
    try:
        yield create_app()
    finally:
        s.allowed_hosts = orig_hosts


def test_openapi_route_traceability(route_app):
    all_routes = _iter_api_routes(route_app)
    protected = all_routes - PUBLIC_ALLOWLIST
    missing = protected - COVERED_PROTECTED_ROUTES
    assert not missing, f"Untested OpenAPI routes found: {sorted(missing)}"


def test_protected_routes_require_auth_401(route_app):
    all_routes = _iter_api_routes(route_app)
    protected = sorted(all_routes - PUBLIC_ALLOWLIST)
    client = TestClient(route_app, raise_server_exceptions=False)

    failures = []
    for method, path in protected:
        url = _fill_path_params(path)
        res = client.request(method, url, json={})
        if res.status_code not in (401, 403):
            failures.append(f"{method} {path} -> {res.status_code}")

    assert not failures, "Protected routes did not return 401/403 without auth:\n" + "\n".join(failures)


def test_ownership_conversations_user_a_vs_user_b(route_app):
    user_a = User(user_id=f"user-a-{uuid.uuid4().hex[:8]}", username="user_a", password_hash="x", role="user")
    user_b = User(user_id=f"user-b-{uuid.uuid4().hex[:8]}", username="user_b", password_hash="x", role="user")

    active_user = {"current": user_a}
    route_app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        client = TestClient(route_app, raise_server_exceptions=False)
        conv_res = client.post("/api/conversations", json={"title": "A Secret", "mode": "chatgpt"})
        assert conv_res.status_code in (200, 201), conv_res.text
        conv_data = conv_res.json()
        conv_id = conv_data.get("conversation_id") or conv_data.get("id")
        assert conv_id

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


def test_ownership_projects_rag_terminal_and_codex_user_a_vs_user_b(route_app, tmp_path: Path):
    user_a = User(user_id=f"user-a-{uuid.uuid4().hex[:8]}", username="user_a2", password_hash="x", role="user")
    user_b = User(user_id=f"user-b-{uuid.uuid4().hex[:8]}", username="user_b2", password_hash="x", role="user")
    (tmp_path / "sample.py").write_text("def f():\n    return 1\n", encoding="utf-8")

    active_user = {"current": user_a}
    route_app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        client = TestClient(route_app, raise_server_exceptions=False)

        # 1. Project created as User A -> User B gets 404
        proj_res = client.post("/api/projects", json={"name": "A-Proj", "workspace_path": str(tmp_path)})
        if proj_res.status_code in (200, 201):
            pid = proj_res.json()["project_id"]
            active_user["current"] = user_b
            for url in [f"/api/projects/{pid}", f"/api/projects/{pid}/files", f"/api/projects/{pid}/languages"]:
                r = client.get(url)
                assert r.status_code in (403, 404), f"GET {url} leaked to User B: {r.status_code}"
            active_user["current"] = user_a

        # 2. Terminal approval created as User A -> User B gets 403/404
        appr_res = client.post("/api/terminal/approvals", json={"command": "echo hi"})
        if appr_res.status_code in (200, 201):
            aid = appr_res.json()["approval_id"]
            active_user["current"] = user_b
            r = client.post(f"/api/terminal/approvals/{aid}/approve", json={})
            assert r.status_code in (403, 404), f"Approve leaked to User B: {r.status_code}"
            active_user["current"] = user_a

        # 3. RAG document delete as User B on nonexistent/other doc -> 404
        active_user["current"] = user_b
        r_rag = client.delete("/api/rag/documents/nonexistent-doc-123")
        assert r_rag.status_code in (403, 404)
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize(
    "path,expected_statuses",
    [
        ("/api/chat", (400, 422)),
        ("/api/chat/stream", (400, 422)),
        ("/api/codex", (400, 422)),
        ("/api/codex/propose-edit", (400, 422)),
        ("/api/codex/apply-edit", (400, 422)),
        ("/api/codex/diff/propose", (400, 422)),
        ("/api/codex/diff/nonexistent-id-123/apply", (400, 404, 422)),
        ("/api/codex/diff/nonexistent-id-123/rollback", (400, 404, 422)),
        ("/api/codex/run-tests", (400, 422)),
        ("/api/projects", (400, 422)),
        ("/api/rag/search", (400, 422)),
        ("/api/rag/documents/search", (400, 422)),
        ("/api/search", (400, 422)),
        ("/api/terminal/approvals", (400, 422)),
    ],
)
def test_post_routes_invalid_payload_and_nonexistent_ids(route_app, path: str, expected_statuses: tuple[int, ...]):
    user = User(user_id=f"user-err-{uuid.uuid4().hex[:8]}", username="user_err", password_hash="x", role="user")
    route_app.dependency_overrides[get_current_user] = lambda: user
    try:
        client = TestClient(route_app, raise_server_exceptions=False)
        res = client.post(path, json={})
        assert res.status_code in expected_statuses, (
            f"POST {path} with {{}} returned {res.status_code}: {res.text}"
        )
        assert "detail" in res.json()
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


def test_trusted_host_rejects_evil_host_400(route_app):
    client = TestClient(route_app, raise_server_exceptions=False)
    res = client.get("/api/health", headers={"Host": "evil.com"})
    assert res.status_code == 400


def test_effective_jwt_secret_validation():
    with pytest.raises(RuntimeError):
        Settings(jwt_secret="", allow_insecure_dev_jwt=False).effective_jwt_secret()

    with pytest.raises(RuntimeError):
        Settings(jwt_secret="too-short", allow_insecure_dev_jwt=False).effective_jwt_secret()

    valid = "a" * 32
    assert Settings(jwt_secret=valid, allow_insecure_dev_jwt=False).effective_jwt_secret() == valid

    dev_secret = Settings(jwt_secret="", allow_insecure_dev_jwt=True).effective_jwt_secret()
    assert len(dev_secret) >= 32


def test_ownership_codex_diff_proposal_and_snapshot_user_a_vs_user_b(route_app, tmp_path: Path):
    from backend.app.api.routes.terminal import get_terminal_manager

    user_a = User(user_id=f"user-a-{uuid.uuid4().hex[:8]}", username="user_a_diff", password_hash="x", role="user")
    user_b = User(user_id=f"user-b-{uuid.uuid4().hex[:8]}", username="user_b_diff", password_hash="x", role="user")
    target = tmp_path / "sample.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    term_mgr = get_terminal_manager()
    ws_token, _ = term_mgr.register_workspace(user_a.user_id, str(tmp_path))

    active_user = {"current": user_a}
    route_app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        client = TestClient(route_app, raise_server_exceptions=False)

        # User A creates a diff proposal
        prop_res = client.post(
            "/api/codex/diff/propose",
            json={
                "workspace_token": ws_token,
                "changes": [
                    {
                        "path": "sample.py",
                        "patches": [
                            {
                                "start_line": 2,
                                "original_text": "    return 1",
                                "replacement_text": "    return 2",
                            }
                        ],
                    }
                ],
            },
        )
        assert prop_res.status_code == 200, prop_res.text
        proposal_id = prop_res.json()["proposal_id"]

        # User A can read their own proposal
        assert client.get(f"/api/codex/diff/{proposal_id}").status_code == 200

        # User B cannot read or apply User A's proposal
        active_user["current"] = user_b
        r_get_b = client.get(f"/api/codex/diff/{proposal_id}")
        assert r_get_b.status_code in (403, 404), r_get_b.text

        r_apply_b = client.post(
            f"/api/codex/diff/{proposal_id}/apply",
            json={"approved": True},
        )
        assert r_apply_b.status_code in (400, 403, 404), r_apply_b.text
        assert target.read_text(encoding="utf-8") == "def f():\n    return 1\n"

        # User A applies to create a valid snapshot
        active_user["current"] = user_a
        r_apply_a = client.post(
            f"/api/codex/diff/{proposal_id}/apply",
            json={"approved": True},
        )
        assert r_apply_a.status_code == 200, r_apply_a.text
        snapshot_id = r_apply_a.json()["snapshot_id"]
        assert target.read_text(encoding="utf-8") == "def f():\n    return 2\n"

        # User B cannot roll back User A's snapshot
        active_user["current"] = user_b
        r_rb_b = client.post(f"/api/codex/diff/{snapshot_id}/rollback", json={})
        assert r_rb_b.status_code in (400, 403, 404), r_rb_b.text
        assert target.read_text(encoding="utf-8") == "def f():\n    return 2\n"
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


def test_ownership_terminal_workspace_and_session_user_a_vs_user_b(route_app, tmp_path: Path):
    from backend.app.api.routes.terminal import get_terminal_manager

    user_a = User(user_id=f"user-a-{uuid.uuid4().hex[:8]}", username="user_a_term", password_hash="x", role="user")
    user_b = User(user_id=f"user-b-{uuid.uuid4().hex[:8]}", username="user_b_term", password_hash="x", role="user")

    term_mgr = get_terminal_manager()
    ws_token, _ = term_mgr.register_workspace(user_a.user_id, str(tmp_path))

    active_user = {"current": user_a}
    route_app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        client = TestClient(route_app, raise_server_exceptions=False)

        # User A creates a terminal session
        sess_res = client.post("/api/terminal/sessions", json={"workspace_token": ws_token})
        assert sess_res.status_code in (200, 201), sess_res.text
        session_id = sess_res.json()["session_id"]

        # User B cannot read workspace status, session output, or delete User A's session
        active_user["current"] = user_b
        assert client.get(f"/api/terminal/workspace-status/{ws_token}").status_code in (403, 404)
        assert client.get(f"/api/terminal/sessions/{session_id}/output").status_code in (403, 404)
        assert client.delete(f"/api/terminal/sessions/{session_id}").status_code in (403, 404)

        # User A's workspace token and session remain intact
        active_user["current"] = user_a
        assert client.get(f"/api/terminal/workspace-status/{ws_token}").status_code == 200
        assert client.get(f"/api/terminal/sessions/{session_id}/output").status_code == 200
        assert client.delete(f"/api/terminal/sessions/{session_id}").status_code in (200, 204)
    finally:
        route_app.dependency_overrides.pop(get_current_user, None)


def test_frontend_rollback_path_matches_backend_route() -> None:
    from pathlib import Path

    import pytest

    from backend.app.api.routes import codex as codex_routes

    api_ts_path = Path(__file__).resolve().parents[3] / "frontend" / "src" / "services" / "api.ts"
    if not api_ts_path.exists():
        pytest.skip("frontend/src/services/api.ts not found in this environment")
    api_ts = api_ts_path.read_text(encoding="utf-8")
    assert "/codex/diff/${encodeURIComponent(snapshotId)}/rollback" in api_ts
    registered = {
        (method, route.path)
        for route in codex_routes.router.routes
        if hasattr(route, "methods")
        for method in route.methods
    }
    assert ("POST", "/api/codex/diff/{snapshot_id}/rollback") in registered
