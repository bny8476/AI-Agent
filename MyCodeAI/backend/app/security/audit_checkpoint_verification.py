"""Read-only audit checkpoint verification and rollback detection (Phase P.28.5)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend.app.database.connection import SessionLocal
from backend.app.database.models import SecurityAuditEvent
from backend.app.security.audit import verify_audit_chain
from backend.app.security.audit_checkpoint import CheckpointError
from backend.app.security.audit_checkpoint_export import _read_consistent_chain_snapshot
from backend.app.security.audit_checkpoint_storage import read_audit_checkpoint


@dataclass(frozen=True)
class CheckpointVerificationResult:
    status: str
    checkpoint_id: Optional[str] = None
    checkpoint_seq: Optional[int] = None
    database_seq: Optional[int] = None
    checkpoint_hash: Optional[str] = None
    database_hash: Optional[str] = None
    anchor_seq: Optional[int] = None
    detail: str = ""


def verify_audit_checkpoint(
    *,
    session_factory=None,
    checkpoint_path: Optional[str | Path] = None,
) -> CheckpointVerificationResult:
    """Read-only comparison of the persisted checkpoint against the database audit chain."""
    factory = session_factory if session_factory is not None else SessionLocal
    try:
        cp = read_audit_checkpoint(checkpoint_path)
    except CheckpointError:
        return CheckpointVerificationResult(
            status="checkpoint_corrupt",
            detail="Persisted checkpoint failed integrity or schema validation.",
        )
    except Exception:
        return CheckpointVerificationResult(
            status="verification_failed",
            detail="Failed to read persisted checkpoint.",
        )

    try:
        chain_res = verify_audit_chain(session_factory=factory)
        snap = _read_consistent_chain_snapshot(factory)
    except Exception:
        return CheckpointVerificationResult(
            status="verification_failed",
            checkpoint_id=cp.checkpoint_id if cp else None,
            checkpoint_seq=cp.chain_seq if cp else None,
            detail="Failed to verify database audit chain.",
        )

    if cp is None:
        if snap is None:
            return CheckpointVerificationResult(
                status="empty_chain",
                detail="No audit events and no checkpoint present.",
            )
        return CheckpointVerificationResult(
            status="verification_failed",
            database_seq=snap["chain_seq"],
            database_hash=snap["record_hash"],
            anchor_seq=snap["anchor_seq"],
            detail="Checkpoint file is missing while audit chain exists.",
        )

    if chain_res.get("status") in ("tampered", "incomplete", "error"):
        return CheckpointVerificationResult(
            status="verification_failed",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=snap["chain_seq"] if snap else None,
            checkpoint_hash=cp.record_hash,
            database_hash=snap["record_hash"] if snap else None,
            anchor_seq=snap["anchor_seq"] if snap else None,
            detail=f"Database audit chain verification returned {chain_res.get('status')}.",
        )

    if snap is None:
        return CheckpointVerificationResult(
            status="database_rollback_detected",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            checkpoint_hash=cp.record_hash,
            detail="Database audit chain is empty behind persisted checkpoint.",
        )

    db_seq = snap["chain_seq"]
    db_hash = snap["record_hash"]
    anchor_seq = snap["anchor_seq"]
    anchor_hash = snap["anchor_hash"]

    if db_seq < cp.chain_seq:
        return CheckpointVerificationResult(
            status="database_rollback_detected",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=db_seq,
            checkpoint_hash=cp.record_hash,
            database_hash=db_hash,
            anchor_seq=anchor_seq,
            detail="Database chain sequence is behind persisted checkpoint.",
        )

    if anchor_seq is not None and cp.chain_seq < anchor_seq:
        return CheckpointVerificationResult(
            status="checkpoint_behind_pruned",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=db_seq,
            checkpoint_hash=cp.record_hash,
            database_hash=db_hash,
            anchor_seq=anchor_seq,
            detail="Checkpoint predates the current pruning boundary.",
        )

    if anchor_seq is not None and cp.chain_seq == anchor_seq:
        if cp.record_hash != anchor_hash:
            return CheckpointVerificationResult(
                status="anchor_inconsistent",
                checkpoint_id=cp.checkpoint_id,
                checkpoint_seq=cp.chain_seq,
                database_seq=db_seq,
                checkpoint_hash=cp.record_hash,
                database_hash=db_hash,
                anchor_seq=anchor_seq,
                detail="Checkpoint hash does not match pruning anchor hash.",
            )
        status = "valid" if db_seq == cp.chain_seq else "checkpoint_behind"
        return CheckpointVerificationResult(
            status=status,
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=db_seq,
            checkpoint_hash=cp.record_hash,
            database_hash=db_hash,
            anchor_seq=anchor_seq,
            detail="Checkpoint matches pruning anchor." if status == "valid" else "Database advanced beyond checkpoint.",
        )

    if db_seq == cp.chain_seq:
        if db_hash == cp.record_hash:
            return CheckpointVerificationResult(
                status="valid",
                checkpoint_id=cp.checkpoint_id,
                checkpoint_seq=cp.chain_seq,
                database_seq=db_seq,
                checkpoint_hash=cp.record_hash,
                database_hash=db_hash,
                anchor_seq=anchor_seq,
                detail="Checkpoint matches database audit chain.",
            )
        return CheckpointVerificationResult(
            status="checkpoint_mismatch",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=db_seq,
            checkpoint_hash=cp.record_hash,
            database_hash=db_hash,
            anchor_seq=anchor_seq,
            detail="Database tip hash does not match checkpoint hash.",
        )

    db = factory()
    try:
        row = db.query(SecurityAuditEvent).filter(SecurityAuditEvent.chain_seq == cp.chain_seq).first()
        if row is None:
            return CheckpointVerificationResult(
                status="verification_failed",
                checkpoint_id=cp.checkpoint_id,
                checkpoint_seq=cp.chain_seq,
                database_seq=db_seq,
                checkpoint_hash=cp.record_hash,
                database_hash=db_hash,
                anchor_seq=anchor_seq,
                detail="Checkpoint sequence not found in retained database chain.",
            )
        if row.record_hash != cp.record_hash:
            return CheckpointVerificationResult(
                status="checkpoint_mismatch",
                checkpoint_id=cp.checkpoint_id,
                checkpoint_seq=cp.chain_seq,
                database_seq=db_seq,
                checkpoint_hash=cp.record_hash,
                database_hash=db_hash,
                anchor_seq=anchor_seq,
                detail="Historical record hash at checkpoint sequence does not match checkpoint.",
            )
        return CheckpointVerificationResult(
            status="checkpoint_behind",
            checkpoint_id=cp.checkpoint_id,
            checkpoint_seq=cp.chain_seq,
            database_seq=db_seq,
            checkpoint_hash=cp.record_hash,
            database_hash=db_hash,
            anchor_seq=anchor_seq,
            detail="Database audit chain has advanced beyond checkpoint.",
        )
    finally:
        db.close()
