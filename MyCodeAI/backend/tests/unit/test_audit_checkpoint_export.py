"""Unit tests for audit checkpoint export integration (Phase P.28.4)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base, SecurityAuditChainAnchor
from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService
from backend.app.security.audit_checkpoint_export import export_audit_checkpoint
from backend.app.security.audit_checkpoint_storage import read_audit_checkpoint


def _make_sf(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'export_test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_export_empty_chain_and_first_export(tmp_path):
    sf = _make_sf(tmp_path)
    cp_path = tmp_path / "cp.json"

    res_empty = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res_empty.status == "empty_chain"
    assert not cp_path.exists()

    svc = SecurityAuditService(session_factory=sf)
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))

    res1 = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res1.status == "exported"
    assert res1.chain_seq == 1
    assert read_audit_checkpoint(cp_path).chain_seq == 1

    res2 = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res2.status == "idempotent"


def test_export_failure_preserves_existing_checkpoint(tmp_path, monkeypatch):
    sf = _make_sf(tmp_path)
    cp_path = tmp_path / "cp.json"
    svc = SecurityAuditService(session_factory=sf)
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))
    assert export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path).status == "exported"
    before = cp_path.read_bytes()

    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))
    monkeypatch.setattr("os.replace", lambda s, d: (_ for _ in ()).throw(OSError("disk full")))
    res_fail = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res_fail.status == "failed"
    assert cp_path.read_bytes() == before


def test_export_rejects_invalid_anchor_gt_tip(tmp_path):
    sf = _make_sf(tmp_path)
    cp_path = tmp_path / "cp.json"
    svc = SecurityAuditService(session_factory=sf)
    svc.record_event(SecurityAuditRecord(event_type="auth.login_succeeded", outcome="success", source="test"))
    with sf() as db:
        db.add(
            SecurityAuditChainAnchor(
                anchor_id="default",
                last_pruned_seq=99,
                last_pruned_hash="a" * 64,
            )
        )
        db.commit()

    res = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
    assert res.status == "failed"
