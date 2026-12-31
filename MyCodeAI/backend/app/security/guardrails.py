"""Centralized Guardrails Engine foundation and output secret redaction."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

REDACTED_MARKER = "[REDACTED_SECRET]"


class PolicyDecision(str, Enum):
    """Standardized Guardrails policy evaluation decisions."""

    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"


@dataclass(frozen=True)
class PolicyEvaluationResult:
    """Structured, non-sensitive result of a Guardrails policy evaluation."""

    decision: PolicyDecision
    policy_id: str
    reason_code: str
    explanation: str
    requires_approval: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RedactionResult:
    """Result of output secret detection and redaction."""

    sanitized_output: Any
    secret_detected: bool
    redaction_count: int
    categories: tuple[str, ...]


_PEM_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
)
_OPENAI_KEY_PATTERN = re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")
_GITHUB_TOKEN_PATTERN = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
)
_GITLAB_TOKEN_PATTERN = re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b")
_AWS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_PATTERN = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/-]{16,}=*")
_REDIS_URL_CRED_PATTERN = re.compile(r"(?i)\b(rediss?://)([^:@/\s]+:[^@/\s]+@)")
_DB_URL_CRED_PATTERN = re.compile(
    r"(?i)\b((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|mssql)://)([^:@/\s]+:[^@/\s]+@)"
)
_GENERIC_ASSIGN_PATTERN = re.compile(
    r"(?i)(\b(?:password|passwd|pwd|api_key|apikey|secret|token|aws_secret_access_key)\s*[:=]\s*)([\"']?)([^\s\"'`]+)\2"
)


class SecretRedactor:
    """Detects and redacts common secret formats in structured tool outputs."""

    def redact(self, value: Any) -> RedactionResult:
        categories: list[str] = []
        count = 0

        def _record(cat: str, n: int) -> None:
            nonlocal count
            if n > 0:
                count += n
                if cat not in categories:
                    categories.append(cat)

        def _redact_str(text: str) -> str:
            text, n = _PEM_PATTERN.subn(REDACTED_MARKER, text)
            _record("pem_private_key", n)

            text, n = _REDIS_URL_CRED_PATTERN.subn(rf"\1{REDACTED_MARKER}@", text)
            _record("redis_url_credentials", n)

            text, n = _DB_URL_CRED_PATTERN.subn(rf"\1{REDACTED_MARKER}@", text)
            _record("database_url_credentials", n)

            text, n = _OPENAI_KEY_PATTERN.subn(REDACTED_MARKER, text)
            _record("openai_api_key", n)

            text, n = _GITHUB_TOKEN_PATTERN.subn(REDACTED_MARKER, text)
            _record("github_token", n)

            text, n = _GITLAB_TOKEN_PATTERN.subn(REDACTED_MARKER, text)
            _record("gitlab_token", n)

            text, n = _AWS_KEY_PATTERN.subn(REDACTED_MARKER, text)
            _record("aws_access_key", n)

            text, n = _JWT_PATTERN.subn(REDACTED_MARKER, text)
            _record("jwt_token", n)

            text, n = _BEARER_PATTERN.subn(rf"\1{REDACTED_MARKER}", text)
            _record("bearer_token", n)

            def _replace_assign(match: re.Match[str]) -> str:
                prefix, quote, val = match.group(1), match.group(2), match.group(3)
                if val == REDACTED_MARKER:
                    return match.group(0)
                return f"{prefix}{quote}{REDACTED_MARKER}{quote}"

            text, n = _GENERIC_ASSIGN_PATTERN.subn(_replace_assign, text)
            _record("generic_secret_assignment", n)
            return text

        def _walk(node: Any) -> Any:
            if isinstance(node, str):
                return _redact_str(node)
            if isinstance(node, dict):
                return {k: _walk(v) for k, v in node.items()}
            if isinstance(node, list):
                return [_walk(item) for item in node]
            if isinstance(node, tuple):
                return tuple(_walk(item) for item in node)
            return node

        sanitized = _walk(value)
        return RedactionResult(
            sanitized_output=sanitized,
            secret_detected=count > 0,
            redaction_count=count,
            categories=tuple(categories),
        )


PolicyEvaluator = Callable[[dict[str, Any]], PolicyEvaluationResult]


class GuardrailsEngine:
    """Centralized Guardrails policy evaluation and output sanitization engine."""

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        self._policies: dict[str, PolicyEvaluator] = {}
        self._redactor = redactor or SecretRedactor()

    def register_policy(self, policy_id: str, evaluator: PolicyEvaluator) -> None:
        self._policies[policy_id] = evaluator

    def evaluate(
        self, policy_id: str, context: dict[str, Any] | None = None
    ) -> PolicyEvaluationResult:
        evaluator = self._policies.get(policy_id)
        if evaluator is None:
            return PolicyEvaluationResult(
                decision=PolicyDecision.BLOCK,
                policy_id=policy_id,
                reason_code="UNKNOWN_POLICY",
                explanation=f"Unknown guardrail policy '{policy_id}' blocked by default.",
                requires_approval=False,
            )
        try:
            return evaluator(context or {})
        except Exception:
            return PolicyEvaluationResult(
                decision=PolicyDecision.BLOCK,
                policy_id=policy_id,
                reason_code="POLICY_EVALUATION_ERROR",
                explanation="Guardrail policy evaluation failed safely.",
                requires_approval=False,
            )

    def sanitize_output(self, output: Any) -> RedactionResult:
        return self._redactor.redact(output)


TOOL_POLICY_IDS: dict[str, str] = {
    "rag": "harness.rag.read",
    "web_search": "harness.web_search.read",
}


def register_default_harness_policies(engine: GuardrailsEngine) -> GuardrailsEngine:
    """Register default read-only pre-execution policies for known Harness tools."""
    engine.register_policy(
        TOOL_POLICY_IDS["rag"],
        lambda _ctx: PolicyEvaluationResult(
            decision=PolicyDecision.ALLOW,
            policy_id=TOOL_POLICY_IDS["rag"],
            reason_code="RAG_READ_ALLOWED",
            explanation="Read-only RAG retrieval permitted.",
        ),
    )
    engine.register_policy(
        TOOL_POLICY_IDS["web_search"],
        lambda _ctx: PolicyEvaluationResult(
            decision=PolicyDecision.ALLOW,
            policy_id=TOOL_POLICY_IDS["web_search"],
            reason_code="WEB_SEARCH_READ_ALLOWED",
            explanation="Read-only web search permitted.",
        ),
    )
    return engine


def build_default_guardrails_engine() -> GuardrailsEngine:
    """Create a GuardrailsEngine pre-populated with default Harness policies."""
    return register_default_harness_policies(GuardrailsEngine())
