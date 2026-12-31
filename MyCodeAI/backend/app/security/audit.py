"""Centralized durable security audit logging service."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from backend.app.database.connection import SessionLocal
from backend.app.database.models import SecurityAuditEvent
from backend.app.security.guardrails import GuardrailsEngine, PolicyDecision

logger = logging.getLogger(__name__)

MAX_METADATA_BYTES = 2048

ALLOWED_EVENT_TYPES: frozenset[str] = frozenset({
    "policy.evaluated",
    "policy.blocked",
    "policy.approval_required",
    "policy.evaluation_failed",
    "tool.started",
    "tool.completed",
    "tool.failed",
    "terminal.approval_requested",
    "terminal.approval_granted",
    "terminal.approval_rejected",
    "terminal.approval_expired",
    "terminal.command_executed",
    "terminal.command_failed",
    "validation.rejected",
    "network.ssrf_blocked",
    "auth.failed",
    "auth.rate_limited",
    "authz.denied",
})

ALLOWED_OUTCOMES: frozenset[str] = frozenset({"success", "denied", "failed"})

ALLOWED_DECISIONS: frozenset[str] = frozenset({
    PolicyDecision.ALLOW.value,
    PolicyDecision.BLOCK.value,
    PolicyDecision.REQUIRE_APPROVAL.value,
})

ALLOWED_METADATA_KEYS: frozenset[str] = frozenset({
    "reason_code",
    "tool_name",
    "operation_category",
    "attempt_count",
    "duration_ms",
    "exit_code",
    "rate_limited",
    "requires_approval",
    "blocked_host_type",
    "status_code",
})

_STRING_LIMITS: dict[str, int] = {
    "event_type": 64,
    "outcome": 24,
    "source": 64,
    "request_id": 64,
    "user_id": 64,
    "session_id": 64,
    "tool_name": 64,
    "policy_id": 128,
    "decision": 24,
    "reason_code": 64,
}


class AuditPersistenceError(RuntimeError):
    """Raised when durable audit persistence fails in fail-closed mode."""


@dataclass(frozen=True)
class SecurityAuditRecord:
    """Validated, immutable input for a security audit event."""

    event_type: str
    outcome: str
    source: str
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    request_id: str | None = None
    user_id: str | None = None
    session_id: str | None = None
    tool_name: str | None = None
    policy_id: str | None = None
    decision: str | None = None
    reason_code: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _validate_bounded_str(name: str, value: str | None, *, required: bool) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{name} is required.")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    limit = _STRING_LIMITS[name]
    if len(value) > limit:
        raise ValueError(f"{name} exceeds maximum length of {limit}.")
    return value


def _validate_and_sanitize_metadata(
    metadata: dict[str, Any] | None,
    guardrails: GuardrailsEngine,
) -> str | None:
    if not metadata:
        return None
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be a dictionary.")

    cleaned: dict[str, str | int | float | bool] = {}
    for key, val in metadata.items():
        if not isinstance(key, str) or key not in ALLOWED_METADATA_KEYS:
            raise ValueError(f"Unsupported metadata key: {key!r}")
        if isinstance(val, bool):
            cleaned[key] = val
        elif isinstance(val, (int, float)):
            cleaned[key] = val
        elif isinstance(val, str):
            sanitized = guardrails.sanitize_output(val)
            cleaned[key] = str(sanitized)
        else:
            raise ValueError(f"Unsupported metadata value type for key {key!r}: {type(val).__name__}")

    encoded = json.dumps(cleaned, separators=(",", ":"), sort_keys=True)
    if len(encoded.encode("utf-8")) > MAX_METADATA_BYTES:
        raise ValueError(f"metadata exceeds maximum serialized size of {MAX_METADATA_BYTES} bytes.")
    return encoded


class SecurityAuditService:
    """Append-only durable security audit logger using isolated SQLAlchemy sessions."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        guardrails: GuardrailsEngine | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._guardrails = guardrails or GuardrailsEngine()

    def record_event(self, event: SecurityAuditRecord, *, fail_closed: bool = False) -> bool:
        """Validate, redact, and durably persist a security audit event."""
        if not isinstance(event, SecurityAuditRecord):
            raise TypeError("event must be a SecurityAuditRecord instance.")

        event_type = _validate_bounded_str("event_type", event.event_type, required=True)
        if event_type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Unsupported event_type: {event_type!r}")

        outcome = _validate_bounded_str("outcome", event.outcome, required=True)
        if outcome not in ALLOWED_OUTCOMES:
            raise ValueError(f"Unsupported outcome: {outcome!r}")

        source = _validate_bounded_str("source", event.source, required=True)
        decision = _validate_bounded_str("decision", event.decision, required=False)
        if decision is not None and decision not in ALLOWED_DECISIONS:
            raise ValueError(f"Unsupported decision: {decision!r}")

        if not isinstance(event.occurred_at, datetime) or event.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be a timezone-aware UTC datetime.")

        metadata_json = _validate_and_sanitize_metadata(event.metadata, self._guardrails)

        row = SecurityAuditEvent(
            event_id=event.event_id,
            event_type=event_type,
            occurred_at=event.occurred_at.astimezone(timezone.utc),
            outcome=outcome,
            source=source,
            request_id=_validate_bounded_str("request_id", event.request_id, required=False),
            user_id=_validate_bounded_str("user_id", event.user_id, required=False),
            session_id=_validate_bounded_str("session_id", event.session_id, required=False),
            tool_name=_validate_bounded_str("tool_name", event.tool_name, required=False),
            policy_id=_validate_bounded_str("policy_id", event.policy_id, required=False),
            decision=decision,
            reason_code=_validate_bounded_str("reason_code", event.reason_code, required=False),
            metadata_json=metadata_json,
        )

        session: Session | None = None
        try:
            session = self._session_factory()
            session.add(row)
            session.commit()
            return True
        except Exception:
            if session is not None:
                try:
                    session.rollback()
                except Exception:
                    pass
            logger.warning(
                "Security audit persistence failed for event_type=%s source=%s",
                event_type,
                source,
            )
            if fail_closed:
                raise AuditPersistenceError("Security audit persistence failed.") from None
            return False
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
