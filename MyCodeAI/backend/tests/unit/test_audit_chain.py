"""Tests for P.24.5 SHA-256 security audit hash chain and verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base, SecurityAuditEvent
from backend.app.security.audit import (
    SecurityAuditRecord,
    SecurityAuditService,
    prune_security_audit_events,
    verify_audit_chain,
)


def _make_sf(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'audit_chain.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_audit_chain_creation_and_verification(tmp_path):
    sf = _make_sf(tmp_path)
    svc = SecurityAuditService(session_factory=sf)
    for i in range(3):
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="test",
                user_id=f"u-{i}",
                reason_code="LOGIN_SUCCESS",
            )
        )
    res = verify_audit_chain(session_factory=sf)
    assert res["status"] == "valid"
    assert res["verified_count"] == 3
    assert res["legacy_count"] == 0


def test_audit_chain_detects_tampering_and_deletion(tmp_path):
    sf = _make_sf(tmp_path)
    svc = SecurityAuditService(session_factory=sf)
    for i in range(3):
        svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_failed",
                outcome="denied",
                source="test",
                reason_code=f"REASON_{i}",
            )
        )

    # Modify middle record
    with sf() as db:
        row = db.query(SecurityAuditEvent).filter(SecurityAuditEvent.chain_seq == 2).first()
        row.reason_code = "TAMPERED"
        db.commit()

    res = verify_audit_chain(session_factory=sf)
    assert res["status"] == "tampered"


def test_audit_chain_survives_retention_pruning_with_anchor(tmp_path):
    sf = _make_sf(tmp_path)
    svc = SecurityAuditService(session_factory=sf)
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    old_ts = now - timedelta(days=40)

    for i in range(2):
        svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_failed",
                outcome="denied",
                source="test",
                occurred_at=old_ts + timedelta(seconds=i),
            )
        )
    svc.record_event(
        SecurityAuditRecord(
            event_type="auth.login_succeeded",
            outcome="success",
            source="test",
            occurred_at=now,
        )
    )

    prune_res = prune_security_audit_events(retention_days=30, batch_size=10, now=now, session_factory=sf)
    assert prune_res["status"] == "ok"
    assert prune_res["deleted_count"] == 2

    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "valid"
    assert ver["verified_count"] == 1
    assert ver["anchor_present"] is True


def test_legacy_unhashed_records_reported_as_legacy_unverified(tmp_path):
    sf = _make_sf(tmp_path)
    with sf() as db:
        db.add(
            SecurityAuditEvent(
                event_id="legacy-1",
                event_type="auth.login_succeeded",
                occurred_at=datetime.now(timezone.utc),
                outcome="success",
                source="legacy",
            )
        )
        db.commit()

    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "legacy_unverified"
    assert ver["legacy_count"] == 1


def test_audit_chain_missing_intermediate_record_is_incomplete(tmp_path):
    sf = _make_sf(tmp_path)
    svc = SecurityAuditService(session_factory=sf)
    for i in range(3):
        svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="test",
                user_id=f"u-{i}",
            )
        )

    with sf() as db:
        db.query(SecurityAuditEvent).filter(SecurityAuditEvent.chain_seq == 2).delete()
        db.commit()

    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "incomplete"
