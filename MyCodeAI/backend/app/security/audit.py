"""Centralized durable security audit logging service."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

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
    "auth.login_succeeded",
    "auth.login_failed",
    "auth.login_rate_limited",
    "auth.logout_succeeded",
    "auth.access_denied",
    "auth.token_invalid",
    "auth.admin_denied",
    "admin.user_suspended",
    "admin.user_reactivated",
    "admin.audit_events_viewed",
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


AUDIT_CHAIN_VERSION = 1
GENESIS_PREV_HASH = "0" * 64


def _normalize_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def canonicalize_audit_payload(
    *,
    chain_seq: int,
    prev_hash: str,
    event_id: str,
    event_type: str,
    occurred_at: datetime,
    outcome: str,
    source: str,
    request_id: Optional[str],
    user_id: Optional[str],
    session_id: Optional[str],
    tool_name: Optional[str],
    policy_id: Optional[str],
    decision: Optional[str],
    reason_code: Optional[str],
    metadata_json: Optional[str],
) -> bytes:
    payload = {
        "v": AUDIT_CHAIN_VERSION,
        "chain_seq": chain_seq,
        "prev_hash": prev_hash,
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": _normalize_utc_iso(occurred_at),
        "outcome": outcome,
        "source": source,
        "request_id": request_id,
        "user_id": user_id,
        "session_id": session_id,
        "tool_name": tool_name,
        "policy_id": policy_id,
        "decision": decision,
        "reason_code": reason_code,
        "metadata_json": metadata_json,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_audit_record_hash(**kwargs: Any) -> str:
    return hashlib.sha256(canonicalize_audit_payload(**kwargs)).hexdigest()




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
            from sqlalchemy import text

            from backend.app.database.models import SecurityAuditChainAnchor

            session = self._session_factory()
            bind = getattr(session, "bind", None)
            dialect_name = bind.dialect.name if bind is not None else ""
            if dialect_name == "sqlite":
                session.rollback()
                session.execute(text("BEGIN IMMEDIATE"))
            elif dialect_name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(924501)"))

            last_row = None
            anchor = None
            if hasattr(session, "query"):
                last_row = (
                    session.query(SecurityAuditEvent)
                    .filter(SecurityAuditEvent.chain_seq.isnot(None))
                    .order_by(SecurityAuditEvent.chain_seq.desc())
                    .first()
                )
            if (
                last_row is not None
                and isinstance(last_row.chain_seq, int)
                and isinstance(last_row.record_hash, str)
                and last_row.record_hash
            ):
                next_seq = last_row.chain_seq + 1
                prev_hash = last_row.record_hash
            else:
                if hasattr(session, "query"):
                    anchor = (
                        session.query(SecurityAuditChainAnchor)
                        .filter(SecurityAuditChainAnchor.anchor_id == "default")
                        .first()
                    )
                if anchor is not None:
                    next_seq = anchor.last_pruned_seq + 1
                    prev_hash = anchor.last_pruned_hash
                else:
                    next_seq = 1
                    prev_hash = GENESIS_PREV_HASH

            row.chain_seq = next_seq
            row.prev_hash = prev_hash
            row.record_hash = compute_audit_record_hash(
                chain_seq=next_seq,
                prev_hash=prev_hash,
                event_id=row.event_id,
                event_type=row.event_type,
                occurred_at=row.occurred_at,
                outcome=row.outcome,
                source=row.source,
                request_id=row.request_id,
                user_id=row.user_id,
                session_id=row.session_id,
                tool_name=row.tool_name,
                policy_id=row.policy_id,
                decision=row.decision,
                reason_code=row.reason_code,
                metadata_json=row.metadata_json,
            )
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


DEFAULT_AUDIT_RETENTION_DAYS = 90
MIN_AUDIT_RETENTION_DAYS = 7
MAX_AUDIT_RETENTION_DAYS = 3650
DEFAULT_PRUNE_BATCH_SIZE = 500


def resolve_audit_retention_days(retention_days: Optional[int] = None) -> int:
    """Validate and resolve the audit retention period in days."""
    if retention_days is None:
        raw = os.getenv("MYCODEAI_AUDIT_RETENTION_DAYS")
        if raw is None or not raw.strip():
            return DEFAULT_AUDIT_RETENTION_DAYS
        try:
            retention_days = int(raw.strip())
        except ValueError as exc:
            raise ValueError("Invalid MYCODEAI_AUDIT_RETENTION_DAYS value.") from exc
    if isinstance(retention_days, bool) or not isinstance(retention_days, int):
        raise ValueError("retention_days must be an integer.")
    if retention_days < MIN_AUDIT_RETENTION_DAYS or retention_days > MAX_AUDIT_RETENTION_DAYS:
        raise ValueError(
            f"retention_days must be between {MIN_AUDIT_RETENTION_DAYS} and {MAX_AUDIT_RETENTION_DAYS}."
        )
    return retention_days


def prune_security_audit_events(
    *,
    retention_days: Optional[int] = None,
    batch_size: int = DEFAULT_PRUNE_BATCH_SIZE,
    now: Optional[datetime] = None,
    session_factory=None,
) -> Dict[str, Any]:
    """Explicitly prune security_audit_events older than the configured UTC cutoff in bounded batches."""
    from backend.app.database.connection import SessionLocal
    from backend.app.database.models import SecurityAuditEvent

    days = resolve_audit_retention_days(retention_days)
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1 or batch_size > 5000:
        raise ValueError("batch_size must be between 1 and 5000.")

    ref_now = now if now is not None else datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    cutoff = ref_now - timedelta(days=days)

    factory = session_factory if session_factory is not None else SessionLocal
    deleted_total = 0
    try:
        while True:
            db = factory()
            try:
                from sqlalchemy import text

                dialect_name = db.bind.dialect.name if db.bind is not None else ""
                if dialect_name == "sqlite":
                    db.rollback()
                    db.execute(text("BEGIN IMMEDIATE"))
                elif dialect_name == "postgresql":
                    db.execute(text("SELECT pg_advisory_xact_lock(924501)"))

                rows_to_delete = (
                    db.query(SecurityAuditEvent)
                    .filter(SecurityAuditEvent.occurred_at < cutoff)
                    .order_by(SecurityAuditEvent.occurred_at.asc(), SecurityAuditEvent.chain_seq.asc())
                    .limit(batch_size)
                    .all()
                )
                if not rows_to_delete:
                    break
                ids = [r.event_id for r in rows_to_delete]
                hashed_in_batch = [
                    r for r in rows_to_delete if r.chain_seq is not None and r.record_hash is not None
                ]
                if hashed_in_batch:
                    from backend.app.database.models import SecurityAuditChainAnchor

                    tip = max(hashed_in_batch, key=lambda r: r.chain_seq)  # type: ignore[arg-type,return-value]
                    anchor = (
                        db.query(SecurityAuditChainAnchor)
                        .filter(SecurityAuditChainAnchor.anchor_id == "default")
                        .first()
                    )
                    if anchor is None:
                        anchor = SecurityAuditChainAnchor(
                            anchor_id="default",
                            last_pruned_seq=tip.chain_seq,
                            last_pruned_hash=tip.record_hash,
                            updated_at=datetime.now(timezone.utc),
                        )
                        db.add(anchor)
                    elif tip.chain_seq is not None and tip.chain_seq > anchor.last_pruned_seq:
                        anchor.last_pruned_seq = tip.chain_seq
                        anchor.last_pruned_hash = tip.record_hash or anchor.last_pruned_hash
                        anchor.updated_at = datetime.now(timezone.utc)
                deleted = (
                    db.query(SecurityAuditEvent)
                    .filter(SecurityAuditEvent.event_id.in_(ids))
                    .delete(synchronize_session=False)
                )
                db.commit()
                deleted_total += int(deleted or 0)
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()
        return {
            "status": "ok",
            "deleted_count": deleted_total,
            "cutoff": cutoff.isoformat(),
            "retention_days": days,
        }
    except Exception:
        return {
            "status": "error",
            "deleted_count": deleted_total,
            "cutoff": cutoff.isoformat(),
            "retention_days": days,
            "error": "Audit pruning failed.",
        }


def verify_audit_chain(*, session_factory=None) -> Dict[str, Any]:
    """Read-only verification of the SHA-256 security audit hash chain."""
    from backend.app.database.connection import SessionLocal
    from backend.app.database.models import SecurityAuditChainAnchor, SecurityAuditEvent

    factory = session_factory if session_factory is not None else SessionLocal
    db = factory()
    try:
        legacy_count = (
            db.query(SecurityAuditEvent)
            .filter(
                (SecurityAuditEvent.chain_seq.is_(None))
                | (SecurityAuditEvent.record_hash.is_(None))
            )
            .count()
        )
        anchor = (
            db.query(SecurityAuditChainAnchor)
            .filter(SecurityAuditChainAnchor.anchor_id == "default")
            .first()
        )
        hashed_rows = (
            db.query(SecurityAuditEvent)
            .filter(SecurityAuditEvent.chain_seq.isnot(None))
            .order_by(SecurityAuditEvent.chain_seq.asc())
            .all()
        )

        expected_seq = anchor.last_pruned_seq + 1 if anchor is not None else 1
        expected_prev = anchor.last_pruned_hash if anchor is not None else GENESIS_PREV_HASH
        verified_count = 0
        incomplete_detected = False

        for row in hashed_rows:
            recomputed = compute_audit_record_hash(
                chain_seq=row.chain_seq,
                prev_hash=row.prev_hash,
                event_id=row.event_id,
                event_type=row.event_type,
                occurred_at=row.occurred_at,
                outcome=row.outcome,
                source=row.source,
                request_id=row.request_id,
                user_id=row.user_id,
                session_id=row.session_id,
                tool_name=row.tool_name,
                policy_id=row.policy_id,
                decision=row.decision,
                reason_code=row.reason_code,
                metadata_json=row.metadata_json,
            )
            if row.record_hash != recomputed:
                return {
                    "status": "tampered",
                    "verified_count": verified_count,
                    "legacy_count": legacy_count,
                    "anchor_present": anchor is not None,
                    "detail": "Record hash mismatch detected.",
                }
            if row.chain_seq != expected_seq or row.prev_hash != expected_prev:
                incomplete_detected = True
            else:
                verified_count += 1
            expected_seq = (row.chain_seq or expected_seq) + 1
            expected_prev = row.record_hash

        if incomplete_detected:
            return {
                "status": "incomplete",
                "verified_count": verified_count,
                "legacy_count": legacy_count,
                "anchor_present": anchor is not None,
                "detail": "Chain sequence or previous-hash discontinuity detected.",
            }

        if legacy_count > 0:
            return {
                "status": "legacy_unverified",
                "verified_count": verified_count,
                "legacy_count": legacy_count,
                "anchor_present": anchor is not None,
                "detail": "Legacy unhashed audit records present.",
            }
        return {
            "status": "valid",
            "verified_count": verified_count,
            "legacy_count": 0,
            "anchor_present": anchor is not None,
            "detail": "Audit chain verified.",
        }
    except Exception:
        return {
            "status": "error",
            "verified_count": 0,
            "legacy_count": 0,
            "anchor_present": False,
            "detail": "Audit chain verification failed.",
        }
    finally:
        db.close()
