"""Unit tests for the centralized GuardrailsEngine and SecretRedactor."""

from __future__ import annotations

import types

import pytest

from backend.app.api.routes.terminal import (
    _approval_to_out,
    _sanitize_terminal_payload,
    get_terminal_output,
)
from backend.app.harness.executor import ToolExecutor
from backend.app.harness.registry import ToolRegistry, ToolResult, ToolSpec
from backend.app.security.guardrails import (
    REDACTED_MARKER,
    GuardrailsEngine,
    PolicyDecision,
    PolicyEvaluationResult,
)


def test_policy_decision_enum_and_results() -> None:
    assert PolicyDecision.ALLOW.value == "ALLOW"
    assert PolicyDecision.BLOCK.value == "BLOCK"
    assert PolicyDecision.REQUIRE_APPROVAL.value == "REQUIRE_APPROVAL"

    engine = GuardrailsEngine()
    engine.register_policy(
        "allow_read",
        lambda ctx: PolicyEvaluationResult(
            decision=PolicyDecision.ALLOW,
            policy_id="allow_read",
            reason_code="READ_ONLY",
            explanation="Read-only operation permitted.",
        ),
    )
    engine.register_policy(
        "require_exec_approval",
        lambda ctx: PolicyEvaluationResult(
            decision=PolicyDecision.REQUIRE_APPROVAL,
            policy_id="require_exec_approval",
            reason_code="APPROVAL_REQUIRED",
            explanation="Command requires explicit user approval.",
            requires_approval=True,
        ),
    )

    allow_res = engine.evaluate("allow_read", {"path": "README.md"})
    assert allow_res.decision is PolicyDecision.ALLOW
    assert allow_res.requires_approval is False

    approval_res = engine.evaluate("require_exec_approval", {"secret": "supersecret"})
    assert approval_res.decision is PolicyDecision.REQUIRE_APPROVAL
    assert approval_res.requires_approval is True
    assert "supersecret" not in approval_res.explanation
    assert "supersecret" not in str(approval_res.metadata)

    unknown_res = engine.evaluate("nonexistent_policy", {"secret": "supersecret"})
    assert unknown_res.decision is PolicyDecision.BLOCK
    assert unknown_res.reason_code == "UNKNOWN_POLICY"
    assert "supersecret" not in unknown_res.explanation


def test_secret_redactor_detects_all_common_formats() -> None:
    engine = GuardrailsEngine()
    samples = [
        "sk-proj-1234567890abcdefghijklmnop",
        "ghp_1234567890abcdefghijklmnopqrstuv",
        "glpat-1234567890abcdefghij",
        "AKIA1234567890ABCDEF",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMSJ9.signature123456",
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456",
        "password=my-fake-password-123",
        'api_key="my-fake-api-key-123"',
        "token=my-fake-token-123",
        "postgresql://dbuser:dbpass123@db.example.com:5432/app",
        "rediss://ruser:rpass123@redis.example.com:6380/0",
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC\n-----END PRIVATE KEY-----",
    ]
    for sample in samples:
        res = engine.sanitize_output(sample)
        assert res.secret_detected is True, f"Failed to detect secret in: {sample}"
        assert res.redaction_count >= 1
        assert REDACTED_MARKER in res.sanitized_output
        assert len(res.categories) >= 1


def test_secret_redactor_structured_immutability_and_false_positives() -> None:
    engine = GuardrailsEngine()
    original = {
        "stdout": "Connected with token=fake-tok-999 and sk-proj-1234567890abcdefghijklmnop",
        "nested": ["normal text", {"pw": "password=fake-pass-123"}],
        "count": 42,
    }
    res = engine.sanitize_output(original)
    assert res.secret_detected is True
    assert res.redaction_count == 3
    assert "fake-tok-999" not in res.sanitized_output["stdout"]
    assert "fake-pass-123" not in res.sanitized_output["nested"][1]["pw"]
    assert res.sanitized_output["count"] == 42
    # Original input must remain unmutated
    assert "fake-tok-999" in original["stdout"]

    benign = "def add(a: int, b: int) -> int:\n    return a + b\n"
    benign_res = engine.sanitize_output(benign)
    assert benign_res.secret_detected is False
    assert benign_res.redaction_count == 0
    assert benign_res.sanitized_output == benign


@pytest.mark.asyncio
async def test_tool_executor_sanitizes_context_blocks_and_error() -> None:
    raw_result = ToolResult(
        context="API key sk-proj-1234567890abcdefghijklmnop and ghp_1234567890abcdefghijklmnopqrstuv",
        blocks=["Bearer abcdefghijklmnopqrstuvwxyz123456", "safe block"],
        used=True,
        error="Failed with eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMSJ9.signature123456",
    )

    async def _fake_handler(_tool_input: object) -> ToolResult:
        return raw_result

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="test", handler=_fake_handler))
    executor = ToolExecutor(registry=registry)

    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="u-1")
    retrieved, _sources, _ws_used, _ws_err, rag_used, rag_err = await executor.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-1",
    )

    assert rag_used is True
    assert retrieved is not None
    assert "sk-proj-" not in retrieved
    assert "ghp_" not in retrieved
    assert REDACTED_MARKER in retrieved
    assert rag_err is not None
    assert "eyJhbGciOiJIUzI1NiJ9" not in rag_err
    assert REDACTED_MARKER in rag_err
    # Original raw_result must not be mutated
    assert "sk-proj-1234567890abcdefghijklmnop" in (raw_result.context or "")


@pytest.mark.asyncio
async def test_tool_executor_fails_closed_when_sanitizer_raises() -> None:
    class _BrokenGuardrails(GuardrailsEngine):
        def sanitize_output(self, output: object) -> object:
            raise RuntimeError("secret-in-exception-should-not-leak")

    async def _fake_handler(_tool_input: object) -> ToolResult:
        return ToolResult(context="sk-proj-1234567890abcdefghijklmnop", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="test", handler=_fake_handler))
    from backend.app.security.guardrails import register_default_harness_policies

    executor = ToolExecutor(
        registry=registry,
        guardrails=register_default_harness_policies(_BrokenGuardrails()),
    )

    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="u-1")
    retrieved, _sources, _ws_used, _ws_err, rag_used, rag_err = await executor.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-2",
    )

    assert "sk-proj-" not in (retrieved or "")
    assert "secret-in-exception-should-not-leak" not in (retrieved or "")
    assert rag_used is False
    assert rag_err == "Tool output sanitization failed."


def test_terminal_output_and_approval_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    raw_output = {
        "stdout": "API=sk-proj-1234567890abcdefghijklmnop",
        "stderr": "ghp_1234567890abcdefghijklmnopqrstuv",
        "exit_code": 0,
    }

    class _FakeManager:
        def get_output(self, *_args: object, **_kwargs: object) -> dict:
            return raw_output

    res = get_terminal_output(
        session_id="s-1",
        stdout_offset=0,
        stderr_offset=0,
        current_user=types.SimpleNamespace(user_id="u-1"),
        manager=_FakeManager(),  # type: ignore[arg-type]
    )
    assert res["exit_code"] == 0
    assert "sk-proj-" not in res["stdout"]
    assert "ghp_" not in res["stderr"]
    assert REDACTED_MARKER in res["stdout"]
    assert REDACTED_MARKER in res["stderr"]

    rec = types.SimpleNamespace(
        approval_id="a-1",
        workspace_token="ws-1",
        working_directory=".",
        command="echo test",
        category="read",
        npm_packages=[],
        status="executed",
        session_id="s-1",
        exit_code=1,
        output="Bearer abcdefghijklmnopqrstuvwxyz123456",
        error="Error with eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMSJ9.signature123456",
    )
    out = _approval_to_out(rec)  # type: ignore[arg-type]
    assert "abcdefghijklmnopqrstuvwxyz123456" not in out.output
    assert "eyJhbGciOiJIUzI1NiJ9" not in (out.error or "")
    assert REDACTED_MARKER in out.output
    assert REDACTED_MARKER in (out.error or "")


def test_terminal_sanitizer_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import HTTPException

    class _BrokenGuardrails(GuardrailsEngine):
        def sanitize_output(self, output: object) -> object:
            raise RuntimeError("secret-in-sanitizer-exception")

    monkeypatch.setattr("backend.app.api.routes.terminal._guardrails", _BrokenGuardrails())
    with pytest.raises(HTTPException) as exc_info:
        _sanitize_terminal_payload({"stdout": "sk-proj-1234567890abcdefghijklmnop"})
    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Terminal output sanitization failed."


@pytest.mark.asyncio
async def test_tool_executor_pre_execution_block_and_require_approval_never_call_handler() -> None:
    from backend.app.security.guardrails import TOOL_POLICY_IDS

    called = 0

    async def _handler(_tool_input: object) -> ToolResult:
        nonlocal called
        called += 1
        return ToolResult(context="should not run", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="test", handler=_handler))
    req = types.SimpleNamespace(rag_mode="documents", web_search=False)
    user = types.SimpleNamespace(user_id="u-1")

    for decision, code in [
        (PolicyDecision.BLOCK, "DENIED"),
        (PolicyDecision.REQUIRE_APPROVAL, "NEEDS_APPROVAL"),
    ]:
        engine = GuardrailsEngine()
        engine.register_policy(
            TOOL_POLICY_IDS["rag"],
            lambda _ctx, d=decision, c=code: PolicyEvaluationResult(
                decision=d,
                policy_id=TOOL_POLICY_IDS["rag"],
                reason_code=c,
                explanation="denied",
                requires_approval=(d is PolicyDecision.REQUIRE_APPROVAL),
            ),
        )
        executor = ToolExecutor(registry=registry, guardrails=engine)
        _ret, _src, _ws, _wse, rag_used, rag_err = await executor.execute(
            request=req,  # type: ignore[arg-type]
            current_user=user,  # type: ignore[arg-type]
            settings=types.SimpleNamespace(),  # type: ignore[arg-type]
            retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
            manager=types.SimpleNamespace(),  # type: ignore[arg-type]
            request_id="req-block",
        )
        assert called == 0
        assert rag_used is False
        assert rag_err is not None and code in rag_err

    # Unregistered policy / exception / invalid result all fail closed
    class _BrokenEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> PolicyEvaluationResult:
            raise RuntimeError("boom")

    for bad_engine in [GuardrailsEngine(), _BrokenEngine()]:
        executor = ToolExecutor(registry=registry, guardrails=bad_engine)
        _ret, _src, _ws, _wse, rag_used, rag_err = await executor.execute(
            request=req,  # type: ignore[arg-type]
            current_user=user,  # type: ignore[arg-type]
            settings=types.SimpleNamespace(),  # type: ignore[arg-type]
            retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
            manager=types.SimpleNamespace(),  # type: ignore[arg-type]
            request_id="req-fail",
        )
        assert called == 0
        assert rag_used is False
        assert rag_err is not None


@pytest.mark.asyncio
async def test_tool_executor_web_search_allow_and_invalid_decisions_and_context() -> None:
    from backend.app.security.guardrails import TOOL_POLICY_IDS

    captured_contexts: list[dict] = []
    ws_called = 0

    async def _ws_handler(_tool_input: object) -> ToolResult:
        nonlocal ws_called
        ws_called += 1
        return ToolResult(context="search sk-proj-1234567890abcdefghijklmnop", used=True)

    registry = ToolRegistry()
    async def _rag_noop(_tool_input: object) -> ToolResult:
        return ToolResult()

    registry.register(ToolSpec(name="rag", description="rag", handler=_rag_noop))
    registry.register(ToolSpec(name="web_search", description="ws", handler=_ws_handler))

    class _SpyEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> PolicyEvaluationResult:
            if context is not None:
                captured_contexts.append(dict(context))
            return super().evaluate(policy_id, context)

    from backend.app.security.guardrails import register_default_harness_policies

    engine = register_default_harness_policies(_SpyEngine())
    executor = ToolExecutor(registry=registry, guardrails=engine)
    req = types.SimpleNamespace(rag_mode="none", web_search=True)
    user = types.SimpleNamespace(user_id="u-1")

    retrieved, _src, ws_used, _wse, _rag_used, _rag_err = await executor.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-ws",
    )
    assert ws_called == 1
    assert ws_used is True
    assert "sk-proj-" not in (retrieved or "")
    assert REDACTED_MARKER in (retrieved or "")
    assert captured_contexts == [
        {
            "tool_name": "web_search",
            "policy_id": TOOL_POLICY_IDS["web_search"],
            "user_id": "u-1",
            "request_id": "req-ws",
        },
        {
            "tool_name": "rag",
            "policy_id": TOOL_POLICY_IDS["rag"],
            "user_id": "u-1",
            "request_id": "req-ws",
        },
    ]

    # None, invalid type, and unsupported decision all fail closed without calling handler
    class _BadReturnEngine(GuardrailsEngine):
        def __init__(self, ret: object) -> None:
            super().__init__()
            self._ret = ret

        def evaluate(self, policy_id: str, context: dict | None = None) -> object:  # type: ignore[override]
            return self._ret

    for bad_ret in [
        None,
        "ALLOW",
        types.SimpleNamespace(decision="MAYBE", reason_code="X"),
    ]:
        bad_exec = ToolExecutor(registry=registry, guardrails=_BadReturnEngine(bad_ret))
        _r, _s, ws_u, ws_e, _ru, _re = await bad_exec.execute(
            request=req,  # type: ignore[arg-type]
            current_user=user,  # type: ignore[arg-type]
            settings=types.SimpleNamespace(),  # type: ignore[arg-type]
            retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
            manager=types.SimpleNamespace(),  # type: ignore[arg-type]
            request_id="req-bad",
        )
        assert ws_called == 1  # unchanged
        assert ws_u is False
        assert ws_e is not None


@pytest.mark.asyncio
async def test_tool_executor_malformed_decision_input_immutability_and_safe_denial_messages() -> None:
    from backend.app.security.guardrails import TOOL_POLICY_IDS, register_default_harness_policies

    called = 0

    async def _handler(_tool_input: object) -> ToolResult:
        nonlocal called
        called += 1
        return ToolResult(context="ok", used=True)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="rag", description="rag", handler=_handler))
    registry.register(ToolSpec(name="web_search", description="ws", handler=_handler))

    req = types.SimpleNamespace(rag_mode="documents", web_search=False, message="sk-proj-1234567890abcdefghijklmnop")
    user = types.SimpleNamespace(user_id="u-1")

    # 1. Malformed decision fields (e.g., decision=None) fail closed without calling handler
    class _MalformedDecisionEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> object:  # type: ignore[override]
            return types.SimpleNamespace(decision=None, policy_id=policy_id, reason_code=None)

    exec_malformed = ToolExecutor(registry=registry, guardrails=_MalformedDecisionEngine())
    _r, _s, _wu, _we, rag_used, rag_err = await exec_malformed.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-malformed",
    )
    assert called == 0
    assert rag_used is False
    assert rag_err is not None
    assert req.rag_mode == "documents"
    assert req.web_search is False
    assert req.message == "sk-proj-1234567890abcdefghijklmnop"

    # 2. Denial messages do not expose internal exception details or sentinel secrets
    class _SecretExceptionEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> PolicyEvaluationResult:
            raise RuntimeError("internal-secret-sk-proj-1234567890abcdefghijklmnop")

    exec_exc = ToolExecutor(registry=registry, guardrails=_SecretExceptionEngine())
    _r2, _s2, _wu2, _we2, rag_used2, rag_err2 = await exec_exc.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-exc",
    )
    assert called == 0
    assert rag_used2 is False
    assert rag_err2 is not None
    assert "internal-secret" not in rag_err2
    assert "sk-proj-" not in rag_err2

    # 3. Policy context does not contain sentinel credentials or secrets from request
    captured: list[dict] = []

    class _SpyEngine(GuardrailsEngine):
        def evaluate(self, policy_id: str, context: dict | None = None) -> PolicyEvaluationResult:
            if context is not None:
                captured.append(dict(context))
            return super().evaluate(policy_id, context)

    exec_spy = ToolExecutor(registry=registry, guardrails=register_default_harness_policies(_SpyEngine()))
    await exec_spy.execute(
        request=req,  # type: ignore[arg-type]
        current_user=user,  # type: ignore[arg-type]
        settings=types.SimpleNamespace(),  # type: ignore[arg-type]
        retrieval=types.SimpleNamespace(),  # type: ignore[arg-type]
        manager=types.SimpleNamespace(),  # type: ignore[arg-type]
        request_id="req-spy",
    )
    assert len(captured) == 1
    assert "sk-proj-" not in str(captured[0])
    assert set(captured[0].keys()) == {"tool_name", "policy_id", "user_id", "request_id"}
    assert captured[0]["policy_id"] == TOOL_POLICY_IDS["rag"]
