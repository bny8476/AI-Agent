"""Integration tests for GET /api/admin/audit-events (Phase P.24.2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user
from backend.app.database.connection import SessionLocal
from backend.app.database.models import SecurityAuditEvent, User
from backend.app.main import app
from backend.app.security.audit import SecurityAuditService


def _seed_audit_events() -> None:
    db = SessionLocal()
    try:
        db.query(SecurityAuditEvent).delete()
        now = datetime.now(timezone.utc)
        events = [
            SecurityAuditEvent(
                event_id="evt-1",
                event_type="auth.login_failed",
                occurred_at=now - timedelta(minutes=3),
                outcome="denied",
                source="auth.routes",
                user_id=None,
                reason_code="INVALID_CREDENTIALS",
                metadata_json='{"secret_token": "should-not-leak"}',
            ),
            SecurityAuditEvent(
                event_id="evt-2",
                event_type="auth.login_succeeded",
                occurred_at=now - timedelta(minutes=2),
                outcome="success",
                source="auth.routes",
                user_id="u-alice",
                reason_code="LOGIN_SUCCESS",
            ),
            SecurityAuditEvent(
                event_id="evt-3",
                event_type="admin.user_suspended",
                occurred_at=now - timedelta(minutes=1),
                outcome="success",
                source="admin.routes",
                user_id="adm-1",
                reason_code="USER_SUSPENDED",
            ),
        ]
        for ev in events:
            db.add(ev)
        db.commit()
    finally:
        db.close()


def test_admin_audit_events_auth_filters_pagination_and_redaction(monkeypatch):
    _seed_audit_events()
    recorded_access = []
    monkeypatch.setattr(
        SecurityAuditService,
        "record_event",
        lambda self, event, *, fail_closed=False: recorded_access.append((event, fail_closed)) or True,
    )

    client = TestClient(app)

    # 1. Unauthenticated -> 401
    app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/api/admin/audit-events").status_code == 401

    # 2. Non-admin -> 403
    non_admin = User(
        user_id="u-alice",
        username="alice",
        email="alice@example.com",
        password_hash="x",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: non_admin
    try:
        assert client.get("/api/admin/audit-events").status_code == 403

        # 3. Admin -> 200, newest-first ordering, no metadata_json leaked
        admin_u = User(
            user_id="adm-1",
            username="adm1",
            email="adm1@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        app.dependency_overrides[get_current_user] = lambda: admin_u
        r_all = client.get("/api/admin/audit-events")
        assert r_all.status_code == 200
        data = r_all.json()
        assert data["total"] == 3
        assert [i["event_id"] for i in data["items"]] == ["evt-3", "evt-2", "evt-1"]
        assert "should-not-leak" not in r_all.text
        assert "metadata" not in data["items"][0]

        # Audit-of-access recorded once
        viewed = [(e, fc) for e, fc in recorded_access if e.event_type == "admin.audit_events_viewed"]
        assert len(viewed) == 1
        assert viewed[0][1] is False

        # 4. Filters
        assert client.get("/api/admin/audit-events?event_type=auth.login_failed").json()["total"] == 1
        assert client.get("/api/admin/audit-events?outcome=denied").json()["total"] == 1
        assert client.get("/api/admin/audit-events?user_id=u-alice").json()["total"] == 1
        assert client.get("/api/admin/audit-events?source=admin.routes").json()["total"] == 1
        assert client.get("/api/admin/audit-events?reason_code=USER_SUSPENDED").json()["total"] == 1

        # 5. Pagination
        p = client.get("/api/admin/audit-events?limit=1&offset=1").json()
        assert p["total"] == 3
        assert [i["event_id"] for i in p["items"]] == ["evt-2"]

        # 6. Invalid pagination bounds -> 422
        assert client.get("/api/admin/audit-events?limit=0").status_code == 422
        assert client.get("/api/admin/audit-events?limit=101").status_code == 422
        assert client.get("/api/admin/audit-events?offset=-1").status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_admin_audit_events_integrity_endpoint(monkeypatch):
    client = TestClient(app)

    # 1. Unauthenticated -> 401
    app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/api/admin/audit-events/integrity").status_code == 401

    # 2. Non-admin -> 403
    non_admin = User(
        user_id="u-alice-int",
        username="aliceint",
        email="aliceint@example.com",
        password_hash="x",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: non_admin
    try:
        assert client.get("/api/admin/audit-events/integrity").status_code == 403

        # 3. Admin -> 200 with sanitized integrity status
        admin_u = User(
            user_id="adm-int-1",
            username="admint1",
            email="admint1@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        app.dependency_overrides[get_current_user] = lambda: admin_u

        monkeypatch.setattr(
            "backend.app.security.audit.verify_audit_chain",
            lambda: {
                "status": "valid",
                "verified_count": 5,
                "legacy_count": 0,
                "anchor_present": False,
                "detail": "Audit chain verified.",
            },
        )
        r_ok = client.get("/api/admin/audit-events/integrity")
        assert r_ok.status_code == 200
        assert r_ok.json() == {
            "status": "valid",
            "verified_count": 5,
            "legacy_count": 0,
            "anchor_present": False,
            "detail": "Audit chain verified.",
        }
    finally:
        app.dependency_overrides.pop(get_current_user, None)
