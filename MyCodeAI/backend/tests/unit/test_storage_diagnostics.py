"""Unit tests for non-blocking storage diagnostics (Phase C.2.15.2)."""

from __future__ import annotations

from collections import namedtuple
from pathlib import Path

import pytest

from backend.app.core.storage_diagnostics import (
    StorageThresholds,
    check_path_storage,
    collect_storage_diagnostics,
)

_Usage = namedtuple("_Usage", ["total", "used", "free"])
GB = 1024 * 1024 * 1024
MB = 1024 * 1024


def test_normal_warning_and_critical_thresholds(monkeypatch: pytest.MonkeyPatch) -> None:
    # Normal: 10 GB free of 50 GB (20%)
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(50 * GB, 40 * GB, 10 * GB))
    res = check_path_storage("sqlite", Path("data/mycodeai.db"))
    assert res.status == "normal"
    assert res.free_pct == 20.0

    # Warning by absolute (< 2 GB, >= 10%): 1.5 GB free of 10 GB (15%)
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(10 * GB, int(8.5 * GB), int(1.5 * GB)))
    assert check_path_storage("sqlite", Path("x")).status == "warning"

    # Warning by percentage (< 10%, >= 2 GB): 3 GB free of 50 GB (6%)
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(50 * GB, 47 * GB, 3 * GB))
    assert check_path_storage("sqlite", Path("x")).status == "warning"

    # Critical by absolute (< 512 MB): 256 MB free of 4 GB (6.25%)
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(4 * GB, 4 * GB - 256 * MB, 256 * MB))
    assert check_path_storage("sqlite", Path("x")).status == "critical"

    # Critical by percentage (< 5%): 1 GB free of 50 GB (2%, critical precedence over warning)
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(50 * GB, 49 * GB, 1 * GB))
    assert check_path_storage("sqlite", Path("x")).status == "critical"

    # Exact boundary: 2 GB free of 20 GB (10.0%) -> normal
    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", lambda _p: _Usage(20 * GB, 18 * GB, 2 * GB))
    assert check_path_storage("sqlite", Path("x")).status == "normal"


def test_invalid_thresholds_rejected() -> None:
    with pytest.raises(ValueError):
        StorageThresholds(warning_free_bytes=100, critical_free_bytes=200)
    with pytest.raises(ValueError):
        StorageThresholds(warning_free_pct=5.0, critical_free_pct=10.0)


def test_missing_or_inaccessible_path_isolated_and_sanitized(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_usage(p: str):
        if "missing" in p:
            raise FileNotFoundError("C:\\secret\\path\\missing")
        return _Usage(50 * GB, 40 * GB, 10 * GB)

    monkeypatch.setattr("backend.app.core.storage_diagnostics.shutil.disk_usage", _fake_usage)
    results = collect_storage_diagnostics({"bad": Path("C:/secret/missing"), "ok": Path("data")})
    assert results[0].status == "unknown"
    assert results[0].error_category == "path_not_found"
    assert "secret" not in (results[0].error_category or "")
    assert results[1].status == "normal"


def test_admin_storage_diagnostics_endpoint_auth_and_health_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import require_admin
    from backend.app.database.models import User
    from backend.app.main import app

    client = TestClient(app)

    # 1. Unauthenticated request rejected
    r_unauth = client.get("/api/admin/diagnostics/storage")
    assert r_unauth.status_code in (401, 403)

    # 2. Authorized admin receives sanitized storage diagnostics
    monkeypatch.setattr(
        "backend.app.core.storage_diagnostics.shutil.disk_usage",
        lambda _p: _Usage(50 * GB, 40 * GB, 10 * GB),
    )
    app.dependency_overrides[require_admin] = lambda: User(
        user_id="admin-1", username="admin", password_hash="x", role="admin", is_active=True
    )
    try:
        r_ok = client.get("/api/admin/diagnostics/storage")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert "locations" in body
        names = {loc["name"] for loc in body["locations"]}
        assert "chroma" in names
        assert "C:\\" not in r_ok.text and "Users" not in r_ok.text
    finally:
        app.dependency_overrides.pop(require_admin, None)

    # 3. Public /api/health does not expose storage details
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert "free_bytes" not in r_health.text
    assert "total_bytes" not in r_health.text


def test_non_admin_user_forbidden_on_storage_diagnostics() -> None:
    from fastapi.testclient import TestClient

    from backend.app.auth.dependencies import get_current_user
    from backend.app.database.models import User
    from backend.app.main import app

    client = TestClient(app)
    app.dependency_overrides[get_current_user] = lambda: User(
        user_id="user-1", username="regular", password_hash="x", role="user", is_active=True
    )
    try:
        resp = client.get("/api/admin/diagnostics/storage")
        assert resp.status_code == 403
        assert "locations" not in resp.text
        assert "free_bytes" not in resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)
