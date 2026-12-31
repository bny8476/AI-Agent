"""Unit tests for non-blocking resource diagnostics (Phase C.2.16.2)."""

from __future__ import annotations

import pytest

from backend.app.core.resource_diagnostics import (
    _parse_proc_kb,
    collect_resource_diagnostics,
)


def test_linux_proc_parsing_and_missing_malformed() -> None:
    assert _parse_proc_kb("Name:\tpython\nVmRSS:\t  102400 kB\n", "VmRSS:") == 100.0
    assert _parse_proc_kb("MemTotal: 8000000 kB\nMemAvailable: 2048000 kB\n", "MemAvailable:") == 2000.0
    assert _parse_proc_kb("VmRSS: not-a-number kB\n", "VmRSS:") is None
    assert _parse_proc_kb("", "VmRSS:") is None


def test_windows_and_unsupported_platform_and_thresholds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.core.resource_diagnostics.sys.platform", "win32")
    monkeypatch.setattr("backend.app.core.resource_diagnostics._windows_process_rss_mb", lambda: 256.0)
    monkeypatch.setattr("backend.app.core.resource_diagnostics._windows_system_avail_mb", lambda: 2048.0)
    res = collect_resource_diagnostics(process_warning_mb=1024.0)
    assert res.status == "normal"
    assert res.process_memory_mb == 256.0
    assert res.system_available_memory_mb == 2048.0

    monkeypatch.setattr("backend.app.core.resource_diagnostics._windows_process_rss_mb", lambda: 1500.0)
    assert collect_resource_diagnostics(process_warning_mb=1024.0).status == "warning"

    monkeypatch.setattr("backend.app.core.resource_diagnostics.sys.platform", "darwin")
    res_mac = collect_resource_diagnostics()
    assert res_mac.status == "unknown"
    assert res_mac.error_category == "unsupported_platform"


def test_admin_resource_diagnostics_endpoint_auth_and_health(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import get_current_user, require_admin
    from backend.app.database.models import User
    from backend.app.main import app

    client = TestClient(app)
    assert client.get("/api/admin/diagnostics/resources").status_code in (401, 403)

    app.dependency_overrides[get_current_user] = lambda: User(
        user_id="u1", username="user", password_hash="x", role="user", is_active=True
    )
    try:
        assert client.get("/api/admin/diagnostics/resources").status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    app.dependency_overrides[require_admin] = lambda: User(
        user_id="a1", username="admin", password_hash="x", role="admin", is_active=True
    )
    try:
        r_ok = client.get("/api/admin/diagnostics/resources")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert "status" in body
        assert "process_memory_mb" in body
    finally:
        app.dependency_overrides.pop(require_admin, None)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert "process_memory_mb" not in r_health.text


def test_admin_diagnostics_overview_auth_and_failure_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import get_current_user, require_admin
    from backend.app.database.models import User
    from backend.app.main import app

    client = TestClient(app)
    assert client.get("/api/admin/diagnostics/overview").status_code in (401, 403)

    app.dependency_overrides[get_current_user] = lambda: User(
        user_id="u1", username="user", password_hash="x", role="user", is_active=True
    )
    try:
        assert client.get("/api/admin/diagnostics/overview").status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    app.dependency_overrides[require_admin] = lambda: User(
        user_id="a1", username="admin", password_hash="x", role="admin", is_active=True
    )
    try:
        # Both succeed
        r_ok = client.get("/api/admin/diagnostics/overview")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert "storage" in body and "resources" in body
        assert body["storage_error"] is None
        assert body["resources_error"] is None

        # Storage fails, resources still succeed
        monkeypatch.setattr(
            "backend.app.api.routes.admin.collect_storage_diagnostics",
            lambda _p: (_ for _ in ()).throw(RuntimeError("secret-disk-err")),
        )
        r_s_fail = client.get("/api/admin/diagnostics/overview")
        assert r_s_fail.status_code == 200
        b_s = r_s_fail.json()
        assert b_s["storage_error"] == "storage_diagnostics_failed"
        assert "secret-disk-err" not in r_s_fail.text
        assert b_s["resources_error"] is None

        # Both fail safely
        monkeypatch.setattr(
            "backend.app.api.routes.admin.collect_resource_diagnostics",
            lambda: (_ for _ in ()).throw(RuntimeError("secret-mem-err")),
        )
        r_both = client.get("/api/admin/diagnostics/overview")
        assert r_both.status_code == 200
        b_both = r_both.json()
        assert b_both["storage_error"] == "storage_diagnostics_failed"
        assert b_both["resources_error"] == "resource_diagnostics_failed"
        assert "secret-mem-err" not in r_both.text
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_admin_diagnostics_overview_resource_failure_preserves_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import require_admin
    from backend.app.core.storage_diagnostics import PathStorageStatus
    from backend.app.database.models import User
    from backend.app.main import app

    storage_calls = 0
    resource_calls = 0

    def _fake_storage(_paths):
        nonlocal storage_calls
        storage_calls += 1
        return [
            PathStorageStatus(
                name="chroma",
                status="normal",
                total_bytes=1000,
                used_bytes=200,
                free_bytes=800,
                free_pct=80.0,
            )
        ]

    def _failing_resource():
        nonlocal resource_calls
        resource_calls += 1
        raise RuntimeError("secret-resource-token-12345")

    monkeypatch.setattr("backend.app.api.routes.admin.collect_storage_diagnostics", _fake_storage)
    monkeypatch.setattr("backend.app.api.routes.admin.collect_resource_diagnostics", _failing_resource)

    client = TestClient(app)
    app.dependency_overrides[require_admin] = lambda: User(
        user_id="a1", username="admin", password_hash="x", role="admin", is_active=True
    )
    try:
        resp = client.get("/api/admin/diagnostics/overview")
        assert resp.status_code == 200
        body = resp.json()
        assert body["storage_error"] is None
        assert body["storage"]["locations"][0]["name"] == "chroma"
        assert body["storage"]["locations"][0]["status"] == "normal"
        assert body["resources_error"] == "resource_diagnostics_failed"
        assert body["resources"]["status"] == "unknown"
        assert "secret-resource-token-12345" not in resp.text
        assert storage_calls == 1
        assert resource_calls == 1
    finally:
        app.dependency_overrides.pop(require_admin, None)
