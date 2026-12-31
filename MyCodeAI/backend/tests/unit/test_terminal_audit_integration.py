"""Unit tests for terminal execution durable audit integration (Phase P.23.3)."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.database.connection import Base, configure_sqlite_pragmas
from backend.app.database.models import SecurityAuditEvent
from backend.app.security.audit import SecurityAuditService
from backend.app.terminal.session_manager import (
    TerminalError,
    TerminalSecurityError,
    TerminalSessionManager,
)


@pytest.fixture()
def audit_db(tmp_path: Path):
    db_file = tmp_path / "terminal_audit_test.db"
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


def _fetch_events(audit_db) -> list[SecurityAuditEvent]:
    with audit_db() as s:
        return list(s.execute(select(SecurityAuditEvent).order_by(SecurityAuditEvent.occurred_at)).scalars().all())


def test_valid_terminal_execution_audits_before_popen_and_excludes_raw_command(
    audit_db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    mgr = TerminalSessionManager(audit_service=svc)
    token, _ = mgr.register_workspace("user-1", str(tmp_path))
    sess = mgr.create_session(owner_id="user-1", workspace_token=token)

    events_at_popen: list[int] = []
    mock_proc = MagicMock()
    mock_proc.poll.return_value = 0
    mock_proc.stdout = io.StringIO("")
    mock_proc.stderr = io.StringIO("")

    def _fake_popen(*_args, **_kwargs):
        events_at_popen.append(len(_fetch_events(audit_db)))
        return mock_proc

    class _StubSandbox:
        def spawn(self, _args, _kwargs):
            events_at_popen.append(len(_fetch_events(audit_db)))
            return type("SP", (), {"proc": mock_proc, "cleanup": lambda self: None})()

    mgr = TerminalSessionManager(audit_service=svc, sandbox_runner=_StubSandbox())
    token, _ = mgr.register_workspace("user-1", str(tmp_path))
    sess = mgr.create_session(owner_id="user-1", workspace_token=token)
    mgr.run_command(sess.session_id, owner_id="user-1", command_str="python --version")

    assert events_at_popen == [1]
    events = _fetch_events(audit_db)
    assert [e.event_type for e in events] == ["policy.evaluated", "terminal.command_executed"]
    assert events[0].outcome == "success"
    assert events[0].decision == "ALLOW"
    assert events[0].user_id == "user-1"
    assert events[0].session_id == sess.session_id
    assert events[0].reason_code == "PRE_EXECUTION_AUTHORIZED"
    assert events[1].outcome == "success"
    assert events[1].reason_code == "PROCESS_STARTED"
    assert "python" not in (events[0].metadata_json or "")
    assert "--version" not in (events[0].metadata_json or "")


def test_pre_execution_audit_failure_prevents_popen_and_hides_db_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FailingSession:
        def add(self, _obj: object) -> None:
            pass

        def commit(self) -> None:
            raise RuntimeError("postgresql+psycopg://admin:supersecret@db.internal/prod")

        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    svc = SecurityAuditService(session_factory=lambda: _FailingSession())  # type: ignore[arg-type]
    mgr = TerminalSessionManager(audit_service=svc)
    token, _ = mgr.register_workspace("user-1", str(tmp_path))
    sess = mgr.create_session(owner_id="user-1", workspace_token=token)

    popen_called = False

    def _fake_popen(*_args, **_kwargs):
        nonlocal popen_called
        popen_called = True
        return MagicMock()

    monkeypatch.setattr("backend.app.terminal.session_manager.subprocess.Popen", _fake_popen)
    with pytest.raises(TerminalError) as exc_info:
        mgr.run_command(sess.session_id, owner_id="user-1", command_str="python --version")

    assert popen_called is False
    assert "supersecret" not in str(exc_info.value)
    assert "postgresql+psycopg" not in str(exc_info.value)


def test_invalid_command_rejected_and_audited_without_raw_command(
    audit_db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    mgr = TerminalSessionManager(audit_service=svc)
    token, _ = mgr.register_workspace("user-2", str(tmp_path))
    sess = mgr.create_session(owner_id="user-2", workspace_token=token)

    popen_called = False

    def _fake_popen(*_args, **_kwargs):
        nonlocal popen_called
        popen_called = True
        return MagicMock()

    monkeypatch.setattr("backend.app.terminal.session_manager.subprocess.Popen", _fake_popen)
    with pytest.raises(TerminalSecurityError):
        mgr.run_command(sess.session_id, owner_id="user-2", command_str="rm -rf / & whoami")

    assert popen_called is False
    events = _fetch_events(audit_db)
    assert len(events) == 1
    assert events[0].event_type == "validation.rejected"
    assert events[0].outcome == "denied"
    assert events[0].reason_code == "COMMAND_VALIDATION_FAILED"
    assert "whoami" not in (events[0].metadata_json or "")


def test_popen_failure_records_terminal_command_failed(
    audit_db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    mgr = TerminalSessionManager(audit_service=svc)
    token, _ = mgr.register_workspace("user-3", str(tmp_path))
    sess = mgr.create_session(owner_id="user-3", workspace_token=token)

    class _BoomSandbox:
        def spawn(self, _args, _kwargs):
            raise OSError("spawn failed")

    mgr = TerminalSessionManager(audit_service=svc, sandbox_runner=_BoomSandbox())
    token, _ = mgr.register_workspace("user-3", str(tmp_path))
    sess = mgr.create_session(owner_id="user-3", workspace_token=token)
    with pytest.raises(OSError):
        mgr.run_command(sess.session_id, owner_id="user-3", command_str="python --version")

    events = _fetch_events(audit_db)
    assert [e.event_type for e in events] == ["policy.evaluated", "terminal.command_failed"]
    assert events[1].outcome == "failed"
    assert events[1].reason_code == "PROCESS_START_FAILED"
