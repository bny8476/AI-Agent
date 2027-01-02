"""Tests for P.23.4 administrative user-management SecurityAuditService integration."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.auth.dependencies import get_current_user
from backend.app.database.connection import SessionLocal
from backend.app.database.models import User
from backend.app.main import app
from backend.app.security.audit import SecurityAuditService


def test_admin_suspend_and_reactivate_audit_events(monkeypatch):
    recorded = []
    monkeypatch.setattr(
        SecurityAuditService,
        "record_event",
        lambda self, event, *, fail_closed=False: recorded.append((event, fail_closed)) or True,
    )

    db = SessionLocal()
    try:
        admin_u = User(
            user_id="adm-audit-1",
            username="admaudit1",
            email="admaudit1@example.com",
            password_hash="x",
            role="admin",
            is_active=True,
        )
        target_u = User(
            user_id="tgt-audit-1",
            username="tgtaudit1",
            email="tgtaudit1@example.com",
            password_hash="x",
            role="user",
            is_active=True,
        )
        db.merge(admin_u)
        db.merge(target_u)
        db.commit()
    finally:
        db.close()

    app.dependency_overrides[get_current_user] = lambda: admin_u
    client = TestClient(app)
    try:
        # 1. Suspend
        r1 = client.post("/api/admin/users/tgt-audit-1/status", json={"is_active": False})
        assert r1.status_code == 200
        assert len(recorded) == 1
        evt1, fc1 = recorded[0]
        assert evt1.event_type == "admin.user_suspended"
        assert evt1.outcome == "success"
        assert evt1.source == "admin.routes"
        assert evt1.user_id == "adm-audit-1"
        assert evt1.metadata == {"target_user_id": "tgt-audit-1"}
        assert fc1 is False

        # 2. Reactivate
        r2 = client.post("/api/admin/users/tgt-audit-1/status", json={"is_active": True})
        assert r2.status_code == 200
        assert len(recorded) == 2
        evt2, fc2 = recorded[1]
        assert evt2.event_type == "admin.user_reactivated"
        assert evt2.outcome == "success"
        assert evt2.user_id == "adm-audit-1"
        assert evt2.metadata == {"target_user_id": "tgt-audit-1"}
        assert fc2 is False
    finally:
        app.dependency_overrides.pop(get_current_user, None)
