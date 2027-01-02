"""Audit checkpoint export integration with consistent database snapshots (Phase P.28.4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import text

from backend.app.database.connection import SessionLocal
from backend.app.database.models import SecurityAuditChainAnchor, SecurityAuditEvent
from backend.app.security.audit import GENESIS_PREV_HASH
from backend.app.security.audit_checkpoint import (
    AuditCheckpoint,
    CheckpointError,
    create_audit_checkpoint_payload,
)
from backend.app.security.audit_checkpoint_storage import (
    CheckpointConflictError,
    CheckpointDurabilityError,
    CheckpointStorageError,
    StaleCheckpointError,
    read_audit_checkpoint,
    write_audit_checkpoint,
)


@dataclass(frozen=True)
class CheckpointExportResult:
    status: str
    checkpoint_id: Optional[str] = None
    chain_seq: Optional[int] = None
    record_hash: Optional[str] = None
    anchor_seq: Optional[int] = None
    detail: str = ""


def _read_consistent_chain_snapshot(session_factory) -> Optional[dict]:
    db = session_factory()
    try:
        dialect_name = db.bind.dialect.name if db.bind is not None else ""
        if dialect_name == "sqlite":
            db.rollback()
            db.execute(text("BEGIN IMMEDIATE"))
        elif dialect_name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(924501)"))

        last_row = (
            db.query(SecurityAuditEvent)
            .filter(SecurityAuditEvent.chain_seq.isnot(None))
            .order_by(SecurityAuditEvent.chain_seq.desc())
            .first()
        )
        anchor = (
            db.query(SecurityAuditChainAnchor)
            .filter(SecurityAuditChainAnchor.anchor_id == "default")
            .first()
        )

        if last_row is None:
            if anchor is None:
                return None
            return {
                "chain_seq": anchor.last_pruned_seq,
                "record_hash": anchor.last_pruned_hash,
                "anchor_seq": anchor.last_pruned_seq,
                "anchor_hash": anchor.last_pruned_hash,
            }

        if last_row.chain_seq is None or not last_row.record_hash:
            raise CheckpointError("Latest chained audit event is missing chain_seq or record_hash.")

        return {
            "chain_seq": last_row.chain_seq,
            "record_hash": last_row.record_hash,
            "anchor_seq": anchor.last_pruned_seq if anchor is not None else None,
            "anchor_hash": anchor.last_pruned_hash if anchor is not None else None,
        }
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()


def export_audit_checkpoint(
    *,
    session_factory=None,
    checkpoint_path: Optional[str | Path] = None,
    created_at: Optional[str] = None,
    checkpoint_id: Optional[str] = None,
    timeout_s: float = 10.0,
) -> CheckpointExportResult:
    """Export a consistent audit-chain snapshot to the independent checkpoint store."""
    factory = session_factory if session_factory is not None else SessionLocal
    try:
        snap = _read_consistent_chain_snapshot(factory)
    except Exception:
        return CheckpointExportResult(status="failed", detail="Failed to read consistent audit-chain snapshot.")

    if snap is None:
        return CheckpointExportResult(status="empty_chain", detail="No chained audit events to checkpoint.")

    ts = created_at or datetime.now(timezone.utc).isoformat()
    cp_id = checkpoint_id or f"cp-{uuid.uuid4().hex[:16]}"
    try:
        cp: AuditCheckpoint = create_audit_checkpoint_payload(
            checkpoint_id=cp_id,
            chain_seq=snap["chain_seq"],
            record_hash=snap["record_hash"],
            anchor_seq=snap["anchor_seq"],
            anchor_hash=snap["anchor_hash"],
            created_at=ts,
        )
    except CheckpointError:
        return CheckpointExportResult(status="failed", detail="Audit-chain snapshot failed checkpoint validation.")

    try:
        existing = read_audit_checkpoint(checkpoint_path)
        is_idempotent = (
            existing is not None
            and existing.chain_seq == cp.chain_seq
            and existing.record_hash == cp.record_hash
        )
        write_audit_checkpoint(cp, checkpoint_path=checkpoint_path, timeout_s=timeout_s)
        return CheckpointExportResult(
            status="idempotent" if is_idempotent else "exported",
            checkpoint_id=cp.checkpoint_id,
            chain_seq=cp.chain_seq,
            record_hash=cp.record_hash,
            anchor_seq=cp.anchor_seq,
            detail="Checkpoint exported." if not is_idempotent else "Checkpoint already up to date.",
        )
    except StaleCheckpointError:
        return CheckpointExportResult(
            status="stale_rejected",
            chain_seq=cp.chain_seq,
            detail="Existing checkpoint has a newer chain_seq.",
        )
    except CheckpointConflictError:
        return CheckpointExportResult(
            status="conflict_rejected",
            chain_seq=cp.chain_seq,
            detail="Existing checkpoint has a conflicting hash at the same chain_seq.",
        )
    except CheckpointDurabilityError:
        return CheckpointExportResult(
            status="durability_uncertain",
            checkpoint_id=cp.checkpoint_id,
            chain_seq=cp.chain_seq,
            record_hash=cp.record_hash,
            anchor_seq=cp.anchor_seq,
            detail="Checkpoint replaced, but directory durability sync failed.",
        )
    except (CheckpointStorageError, CheckpointError):
        return CheckpointExportResult(
            status="failed",
            chain_seq=cp.chain_seq,
            detail="Failed to persist audit checkpoint.",
        )


__all__ = ["CheckpointExportResult", "GENESIS_PREV_HASH", "export_audit_checkpoint"]
