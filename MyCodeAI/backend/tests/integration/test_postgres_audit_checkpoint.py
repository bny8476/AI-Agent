"""PostgreSQL 17 integration tests for P.28 audit checkpoint export, verification, and concurrency (Phase P.29.5)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier, Event

from sqlalchemy import text

from backend.app.database.models import SecurityAuditEvent
from backend.app.security.audit import (
    SecurityAuditRecord,
    SecurityAuditService,
    prune_security_audit_events,
)
from backend.app.security.audit_checkpoint_export import export_audit_checkpoint
from backend.app.security.audit_checkpoint_storage import read_audit_checkpoint
from backend.app.security.audit_checkpoint_verification import verify_audit_checkpoint
from backend.tests.integration.test_postgres_audit_concurrency import (
    _get_postgres_session_factory,
)

_AUDIT_ADVISORY_LOCK_ID = 924501


def test_postgres_checkpoint_export_and_verify(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        for i in range(3):
            assert svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_succeeded",
                    outcome="success",
                    source="pg_checkpoint_test",
                    user_id=f"pg-cp-u-{i}",
                    reason_code="LOGIN_SUCCESS",
                )
            )

        export_res = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert export_res.status == "exported"
        assert export_res.checkpoint is not None
        assert export_res.checkpoint.chain_seq == 3

        persisted = read_audit_checkpoint(cp_path)
        assert persisted is not None
        assert persisted.chain_seq == 3
        assert persisted.record_hash == export_res.checkpoint.record_hash

        ver = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver.status == "valid"
        assert ver.checkpoint_seq == 3
        assert ver.db_tip_seq == 3
    finally:
        engine.dispose()


def test_postgres_checkpoint_export_waits_for_advisory_lock(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_checkpoint_lock_test",
                user_id="pg-lock-u-1",
            )
        )

        lock_acquired = Event()
        release_holder = Event()
        exporter_done = Event()

        def holder():
            with sf() as db:
                with db.begin():
                    db.execute(text(f"SELECT pg_advisory_xact_lock({_AUDIT_ADVISORY_LOCK_ID})"))
                    lock_acquired.set()
                    assert release_holder.wait(timeout=10.0)

        def exporter():
            assert lock_acquired.wait(timeout=10.0)
            try:
                return export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
            finally:
                exporter_done.set()

        with ThreadPoolExecutor(max_workers=2) as pool:
            holder_fut = pool.submit(holder)
            assert lock_acquired.wait(timeout=10.0)
            exporter_fut = pool.submit(exporter)
            try:
                # Exporter must remain blocked while holder owns pg_advisory_xact_lock(924501).
                assert not exporter_done.wait(timeout=0.4)
            finally:
                release_holder.set()

            holder_fut.result(timeout=10.0)
            export_res = exporter_fut.result(timeout=10.0)

        assert export_res.status == "exported"
        assert export_res.checkpoint is not None
        assert export_res.checkpoint.chain_seq == 1

        ver = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver.status == "valid"
    finally:
        engine.dispose()


def test_postgres_concurrent_writer_and_checkpoint_export(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_concurrent_cp",
                user_id="pg-base",
            )
        )

        barrier = Barrier(2)

        def writer():
            barrier.wait(timeout=10.0)
            w_svc = SecurityAuditService(session_factory=sf)
            for i in range(3):
                assert w_svc.record_event(
                    SecurityAuditRecord(
                        event_type="auth.login_succeeded",
                        outcome="success",
                        source="pg_concurrent_cp",
                        user_id=f"pg-w-{i}",
                    )
                )

        def exporter():
            barrier.wait(timeout=10.0)
            return export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)

        with ThreadPoolExecutor(max_workers=2) as pool:
            w_fut = pool.submit(writer)
            e_fut = pool.submit(exporter)
            w_fut.result(timeout=15.0)
            export_res = e_fut.result(timeout=15.0)

        assert export_res.status == "exported"
        ver = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver.status in {"valid", "checkpoint_behind"}
    finally:
        engine.dispose()


def test_postgres_pruning_and_checkpoint_reconciliation(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        now = datetime.now(timezone.utc)
        old_ts = now - timedelta(days=45)
        for i in range(3):
            assert svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_prune_cp",
                    occurred_at=old_ts + timedelta(seconds=i),
                )
            )
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_prune_cp",
                occurred_at=now,
            )
        )

        pre_export = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert pre_export.status == "exported"
        assert pre_export.checkpoint is not None
        assert pre_export.checkpoint.chain_seq == 4

        pruned = prune_security_audit_events(
            retention_days=30,
            session_factory=sf,
            now=now,
        )
        assert pruned == 3

        # Advance chain beyond the pre-prune checkpoint if needed; pre-prune checkpoint at seq 4
        # is still valid or behind_pruned depending on anchor_seq (3 <= 4).
        # Export a second checkpoint at seq 4 with anchor_seq=3, then record & prune past seq 4.
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_prune_cp",
                occurred_at=old_ts + timedelta(seconds=10),
            )
        )
        pruned_2 = prune_security_audit_events(
            retention_days=30,
            session_factory=sf,
            now=now,
        )
        assert pruned_2 == 1

        ver_old = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver_old.status == "checkpoint_behind_pruned"

        post_export = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert post_export.status == "exported"
        ver_new = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver_new.status == "valid"
    finally:
        engine.dispose()


def test_postgres_checkpoint_rollback_detection(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        for i in range(3):
            assert svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_succeeded",
                    outcome="success",
                    source="pg_rollback_cp",
                    user_id=f"pg-rb-{i}",
                )
            )

        export_res = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert export_res.status == "exported"

        with sf() as db:
            db.query(SecurityAuditEvent).filter(SecurityAuditEvent.chain_seq == 3).delete()
            db.commit()

        ver = verify_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ver.status == "database_rollback_detected"
    finally:
        engine.dispose()


def test_postgres_checkpoint_transaction_cleanup_on_failure(tmp_path: Path):
    engine, sf = _get_postgres_session_factory()
    cp_path = tmp_path / "audit_checkpoint.json"
    try:
        svc = SecurityAuditService(session_factory=sf)
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_cleanup_cp",
                user_id="pg-clean-1",
            )
        )

        # Force an invalid checkpoint_path (a directory) to trigger a write failure after snapshot.
        bad_dir = tmp_path / "not_a_file"
        bad_dir.mkdir()
        failed_res = export_audit_checkpoint(session_factory=sf, checkpoint_path=bad_dir)
        assert failed_res.status == "failed"

        # Verify no advisory lock 924501 remains held on PostgreSQL.
        with sf() as db:
            held = db.execute(
                text(
                    "SELECT count(*) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND objid = :lock_id AND granted = true"
                ),
                {"lock_id": _AUDIT_ADVISORY_LOCK_ID},
            ).scalar_one()
            assert held == 0

        # Subsequent valid export must succeed.
        ok_res = export_audit_checkpoint(session_factory=sf, checkpoint_path=cp_path)
        assert ok_res.status == "exported"
    finally:
        engine.dispose()
