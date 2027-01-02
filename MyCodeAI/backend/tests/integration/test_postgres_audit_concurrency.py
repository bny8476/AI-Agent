"""PostgreSQL 17 runtime tests for audit hash chain, retention pruning, and concurrency (Phase P.27.3)."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import SecurityAuditChainAnchor, SecurityAuditEvent
from backend.app.security.audit import (
    SecurityAuditRecord,
    SecurityAuditService,
    prune_security_audit_events,
    verify_audit_chain,
)


def _get_postgres_session_factory():
    db_url = os.getenv("DATABASE_URL", "").strip()
    if not db_url:
        pytest.skip("DATABASE_URL not set; PostgreSQL runtime tests require CI or explicit Postgres DATABASE_URL.")
    if not db_url.startswith("postgresql"):
        pytest.fail(f"Expected PostgreSQL DATABASE_URL, got non-PostgreSQL URL: {db_url.split('://', 1)[0]}")

    engine = create_engine(db_url)
    assert engine.dialect.name == "postgresql"
    sf = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with sf() as db:
        db.query(SecurityAuditEvent).delete()
        db.query(SecurityAuditChainAnchor).delete()
        db.commit()
    return engine, sf


def test_postgres_audit_chain_insertion_and_verification():
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        for i in range(4):
            assert svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_succeeded",
                    outcome="success",
                    source="pg_test",
                    user_id=f"pg-u-{i}",
                    reason_code="LOGIN_SUCCESS",
                )
            )
        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        assert ver["verified_count"] == 4
        assert ver["legacy_count"] == 0
    finally:
        engine.dispose()


def test_postgres_pruning_anchor_and_verification():
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        now = datetime.now(timezone.utc)
        old_ts = now - timedelta(days=45)
        for i in range(3):
            svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_test",
                    occurred_at=old_ts + timedelta(seconds=i),
                )
            )
        svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_test",
                occurred_at=now,
            )
        )

        res = prune_security_audit_events(retention_days=30, batch_size=2, now=now, session_factory=sf)
        assert res["status"] == "ok"
        assert res["deleted_count"] == 3

        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        assert ver["verified_count"] == 1
        assert ver["anchor_present"] is True
    finally:
        engine.dispose()


def test_postgres_concurrent_record_and_prune():
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        now = datetime.now(timezone.utc)
        old_ts = now - timedelta(days=45)
        for i in range(5):
            svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_test",
                    occurred_at=old_ts + timedelta(seconds=i),
                )
            )

        barrier = Barrier(5)

        def _writer(idx: int) -> bool:
            barrier.wait(timeout=10)
            return svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_succeeded",
                    outcome="success",
                    source="pg_concurrent",
                    user_id=f"u-{idx}",
                    occurred_at=now,
                )
            )

        def _pruner() -> dict:
            barrier.wait(timeout=10)
            return prune_security_audit_events(retention_days=30, batch_size=2, now=now, session_factory=sf)

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(_writer, i) for i in range(4)]
            prune_fut = pool.submit(_pruner)
            assert all(f.result(timeout=15) for f in futures)
            prune_res = prune_fut.result(timeout=15)
            assert prune_res["status"] == "ok"

        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        with sf() as db:
            seqs = [r[0] for r in db.query(SecurityAuditEvent.chain_seq).all()]
            assert len(seqs) == len(set(seqs))
    finally:
        engine.dispose()


def test_postgres_failed_audit_event_transaction_rollback_and_recovery():
    """Test A & D: Controlled failure inside record_event() rolls back cleanly; subsequent write succeeds."""
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_rollback",
                user_id="u-init",
            )
        )

        # Inject a failure on commit() inside the transaction
        def failing_sf():
            s = sf()
            orig_commit = s.commit

            def _boom():
                raise RuntimeError("injected_commit_failure")

            s.commit = _boom  # type: ignore[method-assign]
            s._orig_commit = orig_commit  # type: ignore[attr-defined]
            return s

        failing_svc = SecurityAuditService(session_factory=failing_sf)
        assert (
            failing_svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_rollback",
                ),
                fail_closed=False,
            )
            is False
        )

        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        assert ver["verified_count"] == 1

        # Recovery: next event records and links cleanly
        assert svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_rollback",
                user_id="u-recover",
            )
        )
        ver2 = verify_audit_chain(session_factory=sf)
        assert ver2["status"] == "valid"
        assert ver2["verified_count"] == 2
    finally:
        engine.dispose()


def test_postgres_failed_retention_transaction_atomicity():
    """Test B: Controlled failure during pruning rolls back both deletion and anchor."""
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        now = datetime.now(timezone.utc)
        old_ts = now - timedelta(days=45)
        for i in range(2):
            svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_prune_rb",
                    occurred_at=old_ts + timedelta(seconds=i),
                )
            )

        def failing_sf():
            s = sf()

            def _boom():
                raise RuntimeError("injected_prune_commit_failure")

            s.commit = _boom  # type: ignore[method-assign]
            return s

        res = prune_security_audit_events(retention_days=30, batch_size=10, now=now, session_factory=failing_sf)
        assert res["status"] == "error"

        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        assert ver["verified_count"] == 2
        assert ver["anchor_present"] is False
    finally:
        engine.dispose()


def test_postgres_advisory_lock_released_after_rollback():
    """Test C: Advisory lock 924501 is released when a transaction rolls back."""
    from sqlalchemy import text

    engine, sf = _get_postgres_session_factory()
    try:
        s1 = sf()
        try:
            s1.execute(text("SELECT pg_advisory_xact_lock(924501)"))
            s1.rollback()
        finally:
            s1.close()

        s2 = sf()
        try:
            acquired = s2.execute(text("SELECT pg_try_advisory_xact_lock(924501)")).scalar()
            assert acquired is True
            s2.rollback()
        finally:
            s2.close()
    finally:
        engine.dispose()


def _make_monitored_worker_sf(engine):
    """Return (worker_sf, pid_box, pid_ready, listener_fn) with after_begin lock_timeout + PID capture."""
    import threading

    from sqlalchemy import event, text

    worker_sf = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    pid_box: list[int] = []
    pid_ready = threading.Event()

    def _after_begin(session, transaction, connection):
        connection.execute(text("SET LOCAL lock_timeout = '10s'"))
        if not pid_box:
            pid = connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            pid_box.append(int(pid))
            pid_ready.set()

    event.listen(worker_sf, "after_begin", _after_begin)
    return worker_sf, pid_box, pid_ready, _after_begin


def _wait_for_blocking_pid(monitor_session, worker_pid: int, holder_pid: int, timeout_s: float = 5.0) -> None:
    """Poll pg_blocking_pids(worker_pid) until holder_pid appears or raise AssertionError."""
    import time

    from sqlalchemy import text

    deadline = time.monotonic() + timeout_s
    last_blocking = None
    while time.monotonic() < deadline:
        row = monitor_session.execute(
            text("SELECT pg_blocking_pids(:wpid)"),
            {"wpid": worker_pid},
        ).scalar_one()
        blocking = list(row or [])
        last_blocking = blocking
        if holder_pid in blocking:
            return
        time.sleep(0.02)
    raise AssertionError(f"Worker pid={worker_pid} was not blocked by holder pid={holder_pid}; last_blocking={last_blocking}")


def _run_lock_contention_test(*, release_via_commit: bool, worker_fn):
    from sqlalchemy import event, text

    engine, sf = _get_postgres_session_factory()
    holder = sf()
    monitor = sf()
    worker_sf, pid_box, pid_ready, listener = _make_monitored_worker_sf(engine)
    pool = ThreadPoolExecutor(max_workers=1)
    fut = None
    try:
        holder_pid = int(holder.execute(text("SELECT pg_backend_pid()")).scalar_one())
        holder.execute(text("SELECT pg_advisory_xact_lock(924501)"))

        fut = pool.submit(worker_fn, worker_sf)
        assert pid_ready.wait(timeout=5.0), "Worker did not begin transaction in time."
        worker_pid = pid_box[0]
        _wait_for_blocking_pid(monitor, worker_pid, holder_pid, timeout_s=5.0)
        assert not fut.done(), "Worker completed despite holder holding advisory lock 924501."

        if release_via_commit:
            holder.commit()
        else:
            holder.rollback()

        res = fut.result(timeout=15.0)
        return res, sf
    finally:
        try:
            holder.rollback()
        except Exception:
            pass
        try:
            holder.close()
        except Exception:
            pass
        if fut is not None:
            try:
                fut.result(timeout=15.0)
            except Exception:
                pass
        pool.shutdown(wait=True)
        try:
            monitor.close()
        except Exception:
            pass
        try:
            event.remove(worker_sf, "after_begin", listener)
        except Exception:
            pass
        engine.dispose()


def test_postgres_writer_waits_for_advisory_lock_holder():
    """Test A: record_event() waits behind held advisory lock 924501 and completes after commit."""

    def _work(wsf):
        return SecurityAuditService(session_factory=wsf).record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_contention",
                user_id="u-wait-a",
            )
        )

    res, sf = _run_lock_contention_test(release_via_commit=True, worker_fn=_work)
    assert res is True
    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "valid"
    assert ver["verified_count"] == 1


def test_postgres_pruner_waits_for_writer_advisory_lock():
    """Test B: prune_security_audit_events() waits behind held advisory lock 924501 and completes after commit."""
    now = datetime.now(timezone.utc)

    def _work(wsf):
        return prune_security_audit_events(retention_days=30, batch_size=10, now=now, session_factory=wsf)

    res, sf = _run_lock_contention_test(release_via_commit=True, worker_fn=_work)
    assert res["status"] == "ok"
    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "valid"


def test_postgres_waiting_writer_proceeds_after_lock_holder_rollback():
    """Test C: Blocked record_event() proceeds after holder rolls back advisory lock 924501."""

    def _work(wsf):
        return SecurityAuditService(session_factory=wsf).record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_contention_rb",
                user_id="u-wait-c",
            )
        )

    res, sf = _run_lock_contention_test(release_via_commit=False, worker_fn=_work)
    assert res is True
    ver = verify_audit_chain(session_factory=sf)
    assert ver["status"] == "valid"
    assert ver["verified_count"] == 1


def test_postgres_concurrent_pruners():
    """Test D: Two independent concurrent prune_security_audit_events() calls serialize cleanly."""
    engine, sf = _get_postgres_session_factory()
    try:
        svc = SecurityAuditService(session_factory=sf)
        now = datetime.now(timezone.utc)
        old_ts = now - timedelta(days=45)
        for i in range(4):
            svc.record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="pg_conc_prune",
                    occurred_at=old_ts + timedelta(seconds=i),
                )
            )
        svc.record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="pg_conc_prune",
                occurred_at=now,
            )
        )

        barrier = Barrier(2)

        def _prune_worker() -> dict:
            barrier.wait(timeout=10.0)
            return prune_security_audit_events(retention_days=30, batch_size=2, now=now, session_factory=sf)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_prune_worker)
            f2 = pool.submit(_prune_worker)
            r1 = f1.result(timeout=15.0)
            r2 = f2.result(timeout=15.0)

        assert r1["status"] == "ok"
        assert r2["status"] == "ok"
        assert r1["deleted_count"] + r2["deleted_count"] == 4

        ver = verify_audit_chain(session_factory=sf)
        assert ver["status"] == "valid"
        assert ver["verified_count"] == 1
        assert ver["anchor_present"] is True
    finally:
        engine.dispose()
