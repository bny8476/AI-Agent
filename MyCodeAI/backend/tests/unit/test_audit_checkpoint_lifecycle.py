"""End-to-end audit checkpoint lifecycle, recovery, and concurrency tests (Phase P.28.6)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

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


def _make_sf(tmp_path, name: str = "lifecycle.db"):
    engine = create_engine(
        f"sqlite:///{tmp_path / name}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_full_checkpoint_lifecycle_and_advancement(tmp_path):
    sf = _make_sf(tmp_path)
    cp_path = tmp_path / "cp.json"
    svc = SecurityAuditService(session_factory=sf)

    # 1. Empty chain
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "empty_chain"

    # 2. Record initial events & export
    for i in range(3):
        svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="lc", user_id=f"u-{i}"))
    exp1 = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert exp1.status == "exported"
    assert exp1.chain_seq == 3
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "valid"

    # 3. Advance chain -> checkpoint_behind
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="lc", user_id="u-3"))
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "checkpoint_behind"

    # 4. Export newer checkpoint -> valid
    exp2 = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert exp2.status == "exported"
    assert exp2.chain_seq == 4
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "valid"


def test_lifecycle_pruning_and_concurrent_writers_exporter(tmp_path):
    sf = _make_sf(tmp_path, "conc_lc.db")
    cp_path = tmp_path / "cp.json"
    svc = SecurityAuditService(session_factory=sf)
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    old_ts = now - timedelta(days=45)

    svc.record_event(SecurityAuditRecord(event_type="auth.login_failed", outcome="denied", source="lc", occurred_at=old_ts))
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "exported"

    svc.record_event(SecurityAuditRecord(event_type="auth.login_failed", outcome="denied", source="lc", occurred_at=old_ts + timedelta(seconds=1)))
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="lc", occurred_at=now))
    prune_security_audit_events(retention_days=30, now=now, session_factory=sf)
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "checkpoint_behind_pruned"

    # Concurrent writers + exporter + verifier
    barrier = Barrier(3)

    def _writer():
        barrier.wait(timeout=5.0)
        return svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="lc", occurred_at=now))

    def _exporter():
        barrier.wait(timeout=5.0)
        return export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)

    def _verifier():
        barrier.wait(timeout=5.0)
        return verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)

    with ThreadPoolExecutor(max_workers=3) as pool:
        fw = pool.submit(_writer)
        fe = pool.submit(_exporter)
        fv = pool.submit(_verifier)
        assert fw.result(timeout=10.0) is True
        assert fe.result(timeout=10.0).status in ("exported", "idempotent")
        assert fv.result(timeout=10.0).status in ("valid", "checkpoint_behind", "checkpoint_behind_pruned")

    # Final export & read-only verify
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status in ("exported", "idempotent")
    before_bytes = cp_path.read_bytes()
    assert verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "valid"
    assert cp_path.read_bytes() == before_bytes
    with sf() as db:
        assert db.query(SecurityAuditEvent).count() == 2
