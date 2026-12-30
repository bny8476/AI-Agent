import logging
import threading
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_admin
from backend.app.database.connection import get_db
from backend.app.database.models import User
from backend.app.rag.reconcile import reconcile_rag_documents

router = APIRouter(prefix="/api/admin", tags=["admin"])
logger = logging.getLogger(__name__)
_reconcile_lock = threading.Lock()


class AdminUserSummary(BaseModel):
    user_id: str
    email: str | None = None
    role: str
    is_active: bool


class UserStatusUpdateRequest(BaseModel):
    is_active: bool


class RAGReconcileRequest(BaseModel):
    dry_run: bool = True
    confirm: bool = False
    assume_old_before: Optional[datetime] = None


class RAGReconcileResponse(BaseModel):
    dry_run: bool
    status: str
    db_documents: int
    scanned_chunks: int
    orphan_candidates: int
    missing_vectors_count: int
    incomplete_indexing_count: int
    ambiguous_records: int
    deleted_documents: int
    skipped_concurrent: int
    skipped_young: int = 0
    skipped_unknown_age: int = 0
    unknown_age_candidates: int = 0
    failed_count: int
    failed_deletions: List[str]


@router.post("/rag/reconcile", response_model=RAGReconcileResponse)
def reconcile_rag_endpoint(
    payload: RAGReconcileRequest | None = None,
    current_admin: User = Depends(require_admin),
) -> RAGReconcileResponse:
    """Manually trigger RAG reconciliation (process-local single-flight lock)."""
    dry_run = True if payload is None else payload.dry_run
    confirm = False if payload is None else payload.confirm
    assume_old_before = None if payload is None else payload.assume_old_before
    if assume_old_before is not None and not dry_run and not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="assume_old_before with dry_run=false requires confirm=true.",
        )
    if not _reconcile_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="RAG reconciliation is already in progress.",
        )
    try:
        report = reconcile_rag_documents(
            apply=not dry_run,
            assume_old_before=assume_old_before,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RAG reconciliation failed due to database or vector store unavailability.",
        ) from exc
    finally:
        _reconcile_lock.release()

    failed_count = int(report.get("failed_count", 0))
    skipped_young = int(report.get("skipped_young", 0))
    skipped_unknown_age = int(report.get("skipped_unknown_age", 0))
    unknown_age_candidates = int(report.get("unknown_age_candidates", 0))
    result_status = "completed_with_errors" if failed_count > 0 else "completed"
    logger.info(
        "Admin RAG reconcile: user_id=%s dry_run=%s confirm=%s assume_old_before=%s orphan_candidates=%d unknown_age_candidates=%d deleted_documents=%d skipped_young=%d skipped_unknown_age=%d failed_count=%d",
        current_admin.user_id,
        dry_run,
        confirm,
        assume_old_before.isoformat() if assume_old_before is not None else None,
        len(report["orphan_vectors"]),
        unknown_age_candidates,
        int(report["deleted_documents"]),
        skipped_young,
        skipped_unknown_age,
        failed_count,
    )
    return RAGReconcileResponse(
        dry_run=bool(report["dry_run"]),
        status=result_status,
        db_documents=int(report["db_documents"]),
        scanned_chunks=int(report["scanned_chunks"]),
        orphan_candidates=len(report["orphan_vectors"]),
        missing_vectors_count=len(report["missing_vectors"]),
        incomplete_indexing_count=len(report["incomplete_indexing"]),
        ambiguous_records=int(report["ambiguous_records"]),
        deleted_documents=int(report["deleted_documents"]),
        skipped_concurrent=int(report["skipped_concurrent"]),
        skipped_young=skipped_young,
        skipped_unknown_age=skipped_unknown_age,
        unknown_age_candidates=unknown_age_candidates,
        failed_count=failed_count,
        failed_deletions=list(report.get("failed_deletions", [])),
    )


@router.get("/users", response_model=List[AdminUserSummary])
def list_users(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AdminUserSummary]:
    rows = db.query(User).order_by(User.user_id).all()
    return [
        AdminUserSummary(
            user_id=row.user_id,
            email=row.email,
            role=row.role,
            is_active=bool(row.is_active),
        )
        for row in rows
    ]


@router.post("/users/{user_id}/status", response_model=AdminUserSummary)
def update_user_status(
    user_id: str,
    payload: UserStatusUpdateRequest,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserSummary:
    admin_user_id = current_admin.user_id
    if user_id == admin_user_id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot suspend their own account.",
        )

    dialect_name = db.bind.dialect.name if db.bind is not None else ""
    try:
        if dialect_name == "sqlite":
            db.rollback()
            db.execute(text("BEGIN IMMEDIATE"))
            active_admins = (
                db.query(User)
                .filter(User.role == "admin", User.is_active.is_(True))
                .order_by(User.user_id)
                .all()
            )
            target = db.query(User).filter(User.user_id == user_id).first()
        else:
            active_admins = (
                db.query(User)
                .filter(User.role == "admin", User.is_active.is_(True))
                .order_by(User.user_id)
                .with_for_update()
                .all()
            )
            target = next((u for u in active_admins if u.user_id == user_id), None)
            if target is None:
                target = db.query(User).filter(User.user_id == user_id).with_for_update().first()

        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        if not payload.is_active and target.role == "admin" and target.is_active and len(active_admins) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot suspend the last active administrator.",
            )

        if payload.is_active:
            if not target.is_active:
                target.is_active = True
        else:
            if target.is_active:
                target.is_active = False
                target.token_version += 1

        db.commit()
        db.refresh(target)
        return AdminUserSummary(
            user_id=target.user_id,
            email=target.email,
            role=target.role,
            is_active=bool(target.is_active),
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
