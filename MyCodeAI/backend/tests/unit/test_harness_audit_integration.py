"""Unit tests for Harness ToolExecutor and Guardrails durable audit integration (Phase P.23.2)."""

from __future__ import annotations

import types
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.database.connection import Base, configure_sqlite_pragmas
from backend.app.database.models import SecurityAuditEvent
from backend.app.harness.executor import ToolExecutor
from backend.app.harness.registry import ToolRegistry, ToolResult, ToolSpec
from backend.app.security.audit import SecurityAuditService
from backend.app.security.guardrails import (
    TOOL_POLICY_IDS,
    GuardrailsEngine,
    PolicyDecision,
    PolicyEvaluationResult,
    register_default_harness_policies,
)


@pytest.fixture()
def audit_db(tmp_path: Path):
    db_file = tmp_path / "harness_audit_test.db"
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


@pytest.mark.asyncio
async def test_allow_and_tool_completed_records_events_with_context_and_no_secrets(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    called = 0

    async def _rag_handler(_tool_input: object) -> ToolResult:
        nonlocal called
        called += 1
        return ToolResult(context="secret output sk-proj-1234567890abcdefghijklmnop", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="rag", handler=_rag_handler))
    executor = ToolExecutor(
        registry=registry,
        guardrails=register_default_harness_policies(GuardrailsEngine()),
        audit_service=svc,
    )
    req = types.SimpleNamespace(rag_mode="documents", web_search=False, message="prompt sk-proj-9999999999")
    user = types.SimpleNamespace(user_id="user-42")

    await executor.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-allow-1",
    )
    assert called == 1
    events = _fetch_events(audit_db)
    assert [e.event_type for e in events] == ["policy.evaluated", "tool.completed"]
    for ev in events:
        assert ev.request_id == "req-allow-1"
        assert ev.user_id == "user-42"
        assert ev.tool_name == "rag"
        assert ev.policy_id == TOOL_POLICY_IDS["rag"]
        assert "sk-proj-" not in (ev.metadata_json or "")
        assert "prompt" not in (ev.metadata_json or "")
    assert events[0].decision == PolicyDecision.ALLOW.value
    assert events[0].outcome == "success"
    assert events[1].outcome == "success"


@pytest.mark.asyncio
async def test_block_and_require_approval_and_malformed_and_exception_audit_without_calling_handler(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)
    called = 0

    async def _handler(_tool_input: object) -> ToolResult:
        nonlocal called
        called += 1
        return ToolResult(context="ok", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="rag", handler=_handler))
    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="user-1")

    # 1. BLOCK
    eng_block = GuardrailsEngine()
    eng_block.register_policy(
        TOOL_POLICY_IDS["rag"],
        lambda _ctx: PolicyEvaluationResult(
            decision=PolicyDecision.BLOCK,
            policy_id=TOOL_POLICY_IDS["rag"],
            reason_code="EXPLICIT_DENY",
            explanation="denied",
        ),
    )
    await ToolExecutor(registry=registry, guardrails=eng_block, audit_service=svc).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-blk",
    )

    # 2. REQUIRE_APPROVAL
    eng_req = GuardrailsEngine()
    eng_req.register_policy(
        TOOL_POLICY_IDS["rag"],
        lambda _ctx: PolicyEvaluationResult(
            decision=PolicyDecision.REQUIRE_APPROVAL,
            policy_id=TOOL_POLICY_IDS["rag"],
            reason_code="NEEDS_APPROVAL",
            explanation="approval",
            requires_approval=True,
        ),
    )
    await ToolExecutor(registry=registry, guardrails=eng_req, audit_service=svc).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-appr",
    )

    # 3. Unknown policy
    await ToolExecutor(registry=registry, guardrails=GuardrailsEngine(), audit_service=svc).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-unk",
    )

    # 4. Evaluation exception
    class _ExcEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> PolicyEvaluationResult:
            raise RuntimeError("secret-db-err")

    await ToolExecutor(registry=registry, guardrails=_ExcEngine(), audit_service=svc).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-exc",
    )

    assert called == 0
    events = _fetch_events(audit_db)
    assert [(e.request_id, e.event_type, e.outcome) for e in events] == [
        ("req-blk", "policy.blocked", "denied"),
        ("req-appr", "policy.approval_required", "denied"),
        ("req-unk", "policy.blocked", "denied"),
        ("req-exc", "policy.evaluation_failed", "failed"),
    ]


@pytest.mark.asyncio
async def test_handler_exception_records_safe_failure_and_missing_context_ok(audit_db) -> None:
    svc = SecurityAuditService(session_factory=audit_db)

    async def _boom(_tool_input: object) -> ToolResult:
        raise RuntimeError("secret-handler-traceback-sk-proj-1234567890")

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="rag", handler=_boom))
    executor = ToolExecutor(
        registry=registry,
        guardrails=register_default_harness_policies(GuardrailsEngine()),
        audit_service=svc,
    )
    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="")  # missing/empty user_id

    _r, _s, _wu, _we, rag_used, rag_err = await executor.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="",  # missing/empty request_id
    )
    assert rag_used is False
    assert rag_err == "Tool execution failed."
    events = _fetch_events(audit_db)
    assert [e.event_type for e in events] == ["policy.evaluated", "tool.failed"]
    assert events[1].user_id is None
    assert events[1].request_id is None
    assert events[1].reason_code == "HANDLER_EXCEPTION"
    assert "secret-handler-traceback" not in (events[1].metadata_json or "")


@pytest.mark.asyncio
async def test_audit_persistence_failure_does_not_alter_allow_or_block() -> None:
    class _FailingSession:
        def add(self, _obj: object) -> None:
            pass

        def commit(self) -> None:
            raise RuntimeError("db down")

        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    failing_audit = SecurityAuditService(session_factory=lambda: _FailingSession())  # type: ignore[arg-type]
    called = 0

    async def _handler(_tool_input: object) -> ToolResult:
        nonlocal called
        called += 1
        return ToolResult(context="allowed-data", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="rag", handler=_handler))
    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="u-1")

    # ALLOW still executes handler even when audit DB fails
    _r, _s, _wu, _we, rag_used, rag_err = await ToolExecutor(
        registry=registry,
        guardrails=register_default_harness_policies(GuardrailsEngine()),
        audit_service=failing_audit,
    ).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-fail-open",
    )
    assert called == 1
    assert rag_used is True
    assert rag_err is None

    # BLOCK still blocks handler even when audit DB fails
    eng_block = GuardrailsEngine()
    eng_block.register_policy(
        TOOL_POLICY_IDS["rag"],
        lambda _ctx: PolicyEvaluationResult(
            decision=PolicyDecision.BLOCK,
            policy_id=TOOL_POLICY_IDS["rag"],
            reason_code="DENIED",
            explanation="denied",
        ),
    )
    _r2, _s2, _wu2, _we2, rag_used2, rag_err2 = await ToolExecutor(
        registry=registry,
        guardrails=eng_block,
        audit_service=failing_audit,
    ).execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-fail-block",
    )
    assert called == 1  # unchanged
    assert rag_used2 is False
    assert rag_err2 is not None
