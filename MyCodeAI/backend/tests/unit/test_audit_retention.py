"""Tests for P.24.3 security audit retention and pruning policy."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base, SecurityAuditEvent
from backend.app.security.audit import (
    DEFAULT_AUDIT_RETENTION_DAYS,
    MAX_AUDIT_RETENTION_DAYS,
    MIN_AUDIT_RETENTION_DAYS,
    prune_security_audit_events,
    resolve_audit_retention_days,
)


def _make_session_factory(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'audit_prune.db'}")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_retention_config_validation(monkeypatch):
    monkeypatch.delenv("MYCODEAI_AUDIT_RETENTION_DAYS", raising=False)
    assert resolve_audit_retention_days() == DEFAULT_AUDIT_RETENTION_DAYS
    assert resolve_audit_retention_days(MIN_AUDIT_RETENTION_DAYS) == MIN_AUDIT_RETENTION_DAYS
    for bad in (0, -1, MIN_AUDIT_RETENTION_DAYS - 1, MAX_AUDIT_RETENTION_DAYS + 1, True):
        with pytest.raises(ValueError):
            resolve_audit_retention_days(bad)


def test_prune_cutoff_batches_and_idempotency(tmp_path):
    sf = _make_session_factory(tmp_path)
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    cutoff = now - timedelta(days=30)

    with sf() as db:
        # 3 older than cutoff, 1 exactly at cutoff, 1 newer than cutoff
        for idx, ts in enumerate(
            [
                cutoff - timedelta(days=5),
                cutoff - timedelta(hours=1),
                cutoff - timedelta(seconds=1),
                cutoff,
                cutoff + timedelta(seconds=1),
            ]
        ):
            db.add(
                SecurityAuditEvent(
                    event_id=f"ev-{idx}",
                    event_type="admin.audit_events_viewed" if idx == 0 else "auth.login_failed",
                    occurred_at=ts,
                    outcome="denied",
                    source="test",
                )
            )
        db.commit()

    res1 = prune_security_audit_events(retention_days=30, batch_size=2, now=now, session_factory=sf)
    assert res1["status"] == "ok"
    assert res1["deleted_count"] == 3

    with sf() as db:
        remaining = sorted(r.event_id for r in db.query(SecurityAuditEvent).all())
        assert remaining == ["ev-3", "ev-4"]

    # Idempotent repeat
    res2 = prune_security_audit_events(retention_days=30, batch_size=2, now=now, session_factory=sf)
    assert res2["status"] == "ok"
    assert res2["deleted_count"] == 0


def test_prune_db_failure_is_sanitized(tmp_path):
    def broken_factory():
        raise RuntimeError("secret_db_path=/var/lib/sqlite/prod.db")

    res = prune_security_audit_events(retention_days=30, session_factory=broken_factory)
    assert res["status"] == "error"
    assert res["error"] == "Audit pruning failed."
    assert "secret_db_path" not in str(res)


def test_prune_acquires_postgres_advisory_lock():
    """Verify PostgreSQL pruning acquires pg_advisory_xact_lock(924501) before querying chain state."""
    from unittest.mock import MagicMock

    executed_sql = []
    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.execute.side_effect = lambda stmt: executed_sql.append(str(stmt))
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    res = prune_security_audit_events(retention_days=30, session_factory=lambda: mock_db)
    assert res["status"] == "ok"
    assert res["deleted_count"] == 0
    assert any("pg_advisory_xact_lock(924501)" in s for s in executed_sql)
