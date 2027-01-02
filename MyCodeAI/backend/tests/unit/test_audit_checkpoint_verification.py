"""Unit tests for read-only audit checkpoint verification (Phase P.28.5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base, SecurityAuditEvent
from backend.app.security.audit import (
    SecurityAuditRecord,
    SecurityAuditService,
    prune_security_audit_events,
)
from backend.app.security.audit_checkpoint_export import export_audit_checkpoint
from backend.app.security.audit_checkpoint_verification import verify_audit_checkpoint


def _make_sf(tmp_path, name: str = "verify.db"):
    engine = create_engine(
        f"sqlite:///{tmp_path / name}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_verify_valid_behind_and_readonly(tmp_path):
    sf = _make_sf(tmp_path)
    cp_path = tmp_path / "cp.json"

    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "empty_chain"

    svc = SecurityAuditService(session_factory=sf)
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "exported"

    cp_bytes = cp_path.read_bytes()
    res_valid = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res_valid.status == "valid"
    assert cp_path.read_bytes() == cp_bytes

    # Advance DB -> checkpoint_behind
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))
    res_behind = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res_behind.status == "checkpoint_behind"


def test_verify_rollback_mismatch_corrupt_and_pruned(tmp_path):
    sf = _make_sf(tmp_path, "rb.db")
    cp_path = tmp_path / "cp.json"
    svc = SecurityAuditService(session_factory=sf)
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    old_ts = now - timedelta(days=45)

    svc.record_event(
        SecurityAuditRecord(event_type="auth.login_failed", outcome="denied", source="test", occurred_at=old_ts)
    )
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "exported"

    # Prune past checkpoint (seq=1 and seq=2 pruned -> anchor_seq=2 > cp.chain_seq=1) -> checkpoint_behind_pruned
    svc.record_event(
        SecurityAuditRecord(
            event_type="auth.login_failed",
            outcome="denied",
            source="test",
            occurred_at=old_ts + timedelta(seconds=1),
        )
    )
    svc.record_event(
        SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test", occurred_at=now)
    )
    prune_security_audit_events(retention_days=30, now=now, session_factory=sf)
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "checkpoint_behind_pruned"

    # Export at tip (seq=3), then delete seq=3 -> database_rollback_detected
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "exported"
    with sf() as db:
        db.query(SecurityAuditEvent).filter(SecurityAuditEvent.chain_seq == 3).delete()
        db.commit()
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "database_rollback_detected"

    # Corrupt checkpoint -> checkpoint_corrupt
    cp_path.write_bytes(b"{corrupt")
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "checkpoint_corrupt"
