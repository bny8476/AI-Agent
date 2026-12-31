"""Unit tests for centralized durable security audit logging (Phase P.23.1)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database.connection import Base, configure_sqlite_pragmas
from backend.app.database.models import SecurityAuditEvent
from backend.app.security.audit import (
    MAX_METADATA_BYTES,
    AuditPersistenceError,
    SecurityAuditRecord,
    SecurityAuditService,
)
from backend.app.security.guardrails import REDACTED_MARKER


@pytest.fixture()
def audit_db(tmp_path: Path):
    db_file = tmp_path / "audit_test.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    configure_sqlite_pragmas(engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    try:
        yield factory
    finally:
        engine.dispose()


def test_valid_event_creation_unique_id_and_utc_timestamp(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    r1 = SecurityAuditRecord(event_type="policy.evaluated", outcome="success", source="harness")
    r2 = SecurityAuditRecord(event_type="policy.evaluated", outcome="success", source="harness")
    assert r1.event_id != r2.event_id
    assert r1.occurred_at.tzinfo == timezone.utc
    assert svc.record_event(r1) is True
    assert svc.record_event(r2) is True


def test_required_and_enum_validation_and_string_bounds(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)

    with pytest.raises(ValueError):
        svc.record_event(SecurityAuditRecord(event_type="", outcome="success", source="harness"))
    with pytest.raises(ValueError):
        svc.record_event(SecurityAuditRecord(event_type="unknown.event", outcome="success", source="harness"))
    with pytest.raises(ValueError):
        svc.record_event(SecurityAuditRecord(event_type="policy.evaluated", outcome="maybe", source="harness"))
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.evaluated",
                outcome="success",
                source="harness",
                decision="MAYBE",
            )
        )
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.evaluated",
                outcome="success",
                source="harness",
                occurred_at=datetime(2026, 1, 1, 0, 0, 0),  # naive datetime
            )
        )
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.evaluated",
                outcome="success",
                source="x" * 65,
            )
        )


def test_metadata_allowlist_types_size_and_secret_redaction(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)

    # Allowlisted metadata + secret redaction
    rec = SecurityAuditRecord(
        event_type="policy.blocked",
        outcome="denied",
        source="harness",
        metadata={
            "reason_code": "token sk-proj-1234567890abcdefghijklmnop",
            "attempt_count": 2,
            "requires_approval": True,
        },
    )
    assert svc.record_event(rec) is True

    with audit_db() as check_session:
        row = check_session.execute(
            select(SecurityAuditEvent).where(SecurityAuditEvent.event_id == rec.event_id)
        ).scalar_one()
        parsed = json.loads(row.metadata_json or "{}")
        assert "sk-proj-" not in row.metadata_json
        assert REDACTED_MARKER in parsed["reason_code"]
        assert parsed["attempt_count"] == 2
        assert parsed["requires_approval"] is True

    # Unknown metadata key rejected
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.blocked",
                outcome="denied",
                source="harness",
                metadata={"raw_command": "rm -rf /"},
            )
        )

    # Nested object / exception message rejected
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.blocked",
                outcome="denied",
                source="harness",
                metadata={"reason_code": {"nested": "bad"}},
            )
        )

    # Oversized metadata rejected
    with pytest.raises(ValueError):
        svc.record_event(
            SecurityAuditRecord(
                event_type="policy.blocked",
                outcome="denied",
                source="harness",
                metadata={"reason_code": "a" * (MAX_METADATA_BYTES + 10)},
            )
        )


def test_session_isolation_from_caller_rollback_and_close_lifecycle(audit_db) -> None:
    closed_flags: list[bool] = []

    def _tracking_factory() -> Session:
        s = audit_db()
        orig_close = s.close

        def _wrapped_close() -> None:
            closed_flags.append(True)
            orig_close()

        s.close = _wrapped_close  # type: ignore[method-assign]
        return s

    svc = SecurityAuditService(session_factory=_tracking_factory)
    rec = SecurityAuditRecord(event_type="tool.started", outcome="success", source="harness", request_id="req-1")

    with audit_db() as caller_session:
        assert svc.record_event(rec) is True
        caller_session.rollback()

    assert closed_flags == [True]
    with audit_db() as verify_session:
        row = verify_session.execute(
            select(SecurityAuditEvent).where(SecurityAuditEvent.event_id == rec.event_id)
        ).scalar_one_or_none()
        assert row is not None
        assert row.request_id == "req-1"


def test_persistence_failure_fail_open_and_fail_closed_and_rollback() -> None:
    events: list[str] = []

    class _FailingSession:
        def add(self, _obj: object) -> None:
            events.append("add")

        def commit(self) -> None:
            events.append("commit")
            raise RuntimeError("postgresql+psycopg://secret_user:secret_pass@db.internal/prod")

        def rollback(self) -> None:
            events.append("rollback")

        def close(self) -> None:
            events.append("close")

    svc = SecurityAuditService(session_factory=lambda: _FailingSession())  # type: ignore[arg-type]
    rec = SecurityAuditRecord(event_type="terminal.command_executed", outcome="success", source="terminal")

    assert svc.record_event(rec, fail_closed=False) is False
    assert events == ["add", "commit", "rollback", "close"]

    events.clear()
    with pytest.raises(AuditPersistenceError) as exc_info:
        svc.record_event(rec, fail_closed=True)
    assert "secret_user" not in str(exc_info.value)
    assert "secret_pass" not in str(exc_info.value)
    assert "postgresql+psycopg" not in str(exc_info.value)
    assert events == ["add", "commit", "rollback", "close"]


def test_concurrent_writes_and_append_only_surface(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    assert not hasattr(svc, "update_event")
    assert not hasattr(svc, "delete_event")

    def _write(idx: int) -> bool:
        return svc.record_event(
            SecurityAuditRecord(
                event_type="tool.completed",
                outcome="success",
                source="harness",
                request_id=f"req-{idx}",
            )
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_write, range(12)))

    assert all(results)
    with audit_db() as verify_session:
        rows = verify_session.execute(select(SecurityAuditEvent)).scalars().all()
        assert len(rows) == 12
