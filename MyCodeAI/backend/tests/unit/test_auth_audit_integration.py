"""Tests for P.23.3 authentication and authorization SecurityAuditService integration."""

from __future__ import annotations

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user, require_admin
from backend.app.database.models import User
from backend.app.main import app
from backend.app.security.audit import SecurityAuditService


def test_get_current_user_and_require_admin_audit_events(monkeypatch):
    recorded = []
    monkeypatch.setattr(
        SecurityAuditService,
        "record_event",
        lambda self, event, *, fail_closed=False: recorded.append((event, fail_closed)) or True,
    )

    # 1. Missing token -> single auth.access_denied event, fail_closed=False
    app.dependency_overrides.pop(get_current_user, None)
    client = TestClient(app)
    r_unauth = client.get("/api/admin/diagnostics/overview")
    assert r_unauth.status_code == 401
    assert len(recorded) == 1
    evt, fc = recorded[0]
    assert evt.event_type == "auth.access_denied"
    assert evt.outcome == "denied"
    assert evt.reason_code == "MISSING_TOKEN"
    assert evt.user_id is None
    assert fc is False

    # 2. Non-admin user -> single auth.admin_denied event with user_id
    recorded.clear()
    non_admin = User(
        user_id="u-nonadmin-1",
        username="nonadmin",
        email="nonadmin@example.com",
        password_hash="x",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: non_admin
    try:
        r_forbid = client.get("/api/admin/diagnostics/overview")
        assert r_forbid.status_code == 403
        assert len(recorded) == 1
        evt2, fc2 = recorded[0]
        assert evt2.event_type == "auth.admin_denied"
        assert evt2.outcome == "denied"
        assert evt2.reason_code == "ADMIN_ROLE_REQUIRED"
        assert evt2.user_id == "u-nonadmin-1"
        assert fc2 is False
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_audit_persistence_failure_does_not_alter_authz_outcome(monkeypatch):
    monkeypatch.setattr(
        SecurityAuditService,
        "record_event",
        lambda self, event, *, fail_closed=False: (_ for _ in ()).throw(RuntimeError("audit db down")),
    )
    non_admin = User(
        user_id="u-nonadmin-2",
        username="nonadmin2",
        email="nonadmin2@example.com",
        password_hash="x",
        role="user",
        is_active=True,
    )
    try:
        require_admin(current_user=non_admin)
        raise AssertionError("Expected HTTPException(403)")
    except HTTPException as exc:
        assert exc.status_code == 403
