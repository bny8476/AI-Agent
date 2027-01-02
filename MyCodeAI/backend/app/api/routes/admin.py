import logging
import threading
from dataclasses import asdict
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_admin
from backend.app.config.settings import PROJECT_ROOT, get_settings
from backend.app.core.resource_diagnostics import collect_resource_diagnostics
from backend.app.core.storage_diagnostics import collect_storage_diagnostics
from backend.app.database.connection import get_db
from backend.app.database.models import SecurityAuditEvent, User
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


def _record_admin_audit(
    *,
    event_type: str,
    admin_user_id: str,
    target_user_id: str,
    reason_code: str,
) -> None:
    try:
        from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type=event_type,
                outcome="success",
                source="admin.routes",
                user_id=admin_user_id,
                reason_code=reason_code,
                metadata={"target_user_id": target_user_id},
            ),
            fail_closed=False,
        )
    except Exception:
        pass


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

        was_active = bool(target.is_active)
        if payload.is_active:
            if not target.is_active:
                target.is_active = True
        else:
            if target.is_active:
                target.is_active = False
                target.token_version += 1

        db.commit()
        db.refresh(target)
        if payload.is_active and not was_active:
            _record_admin_audit(
                event_type="admin.user_reactivated",
                admin_user_id=admin_user_id,
                target_user_id=target.user_id,
                reason_code="USER_REACTIVATED",
            )
        elif not payload.is_active and was_active:
            _record_admin_audit(
                event_type="admin.user_suspended",
                admin_user_id=admin_user_id,
                target_user_id=target.user_id,
                reason_code="USER_SUSPENDED",
            )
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


class StorageLocationOut(BaseModel):
    name: str
    status: str
    total_bytes: Optional[int] = None
    used_bytes: Optional[int] = None
    free_bytes: Optional[int] = None
    free_pct: Optional[float] = None
    error_category: Optional[str] = None


class StorageDiagnosticsResponse(BaseModel):
    locations: List[StorageLocationOut]


class AdminAuditEventItem(BaseModel):
    event_id: str
    event_type: str
    occurred_at: str
    outcome: str
    source: str
    request_id: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    tool_name: Optional[str] = None
    policy_id: Optional[str] = None
    decision: Optional[str] = None
    reason_code: Optional[str] = None


class AdminAuditEventsResponse(BaseModel):
    items: list[AdminAuditEventItem]
    total: int
    limit: int
    offset: int


@router.get("/audit-events", response_model=AdminAuditEventsResponse)
def list_audit_events(
    event_type: Optional[str] = Query(default=None, min_length=1, max_length=64),
    outcome: Optional[str] = Query(default=None, min_length=1, max_length=24),
    user_id: Optional[str] = Query(default=None, min_length=1, max_length=64),
    source: Optional[str] = Query(default=None, min_length=1, max_length=64),
    reason_code: Optional[str] = Query(default=None, min_length=1, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminAuditEventsResponse:
    try:
        query = db.query(SecurityAuditEvent)
        if event_type is not None:
            query = query.filter(SecurityAuditEvent.event_type == event_type)
        if outcome is not None:
            query = query.filter(SecurityAuditEvent.outcome == outcome)
        if user_id is not None:
            query = query.filter(SecurityAuditEvent.user_id == user_id)
        if source is not None:
            query = query.filter(SecurityAuditEvent.source == source)
        if reason_code is not None:
            query = query.filter(SecurityAuditEvent.reason_code == reason_code)

        total = query.count()
        rows = (
            query.order_by(
                SecurityAuditEvent.occurred_at.desc(),
                SecurityAuditEvent.event_id.desc(),
            )
            .offset(offset)
            .limit(limit)
            .all()
        )
        items = [
            AdminAuditEventItem(
                event_id=row.event_id,
                event_type=row.event_type,
                occurred_at=row.occurred_at.isoformat() if row.occurred_at else "",
                outcome=row.outcome,
                source=row.source,
                request_id=row.request_id,
                user_id=row.user_id,
                session_id=row.session_id,
                tool_name=row.tool_name,
                policy_id=row.policy_id,
                decision=row.decision,
                reason_code=row.reason_code,
            )
            for row in rows
        ]
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve audit events.",
        ) from exc

    try:
        from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type="admin.audit_events_viewed",
                outcome="success",
                source="admin.routes",
                user_id=current_admin.user_id,
                reason_code="AUDIT_EVENTS_VIEWED",
            ),
            fail_closed=False,
        )
    except Exception:
        pass

    return AdminAuditEventsResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


class AdminAuditIntegrityResponse(BaseModel):
    status: str
    verified_count: int
    legacy_count: int
    anchor_present: bool
    detail: str


@router.get("/audit-events/integrity", response_model=AdminAuditIntegrityResponse)
def get_audit_events_integrity(
    current_admin: User = Depends(require_admin),
) -> AdminAuditIntegrityResponse:
    from backend.app.security.audit import verify_audit_chain

    res = verify_audit_chain()
    return AdminAuditIntegrityResponse(
        status=str(res.get("status", "error")),
        verified_count=int(res.get("verified_count", 0)),
        legacy_count=int(res.get("legacy_count", 0)),
        anchor_present=bool(res.get("anchor_present", False)),
        detail=str(res.get("detail", "Audit chain verification failed.")),
    )


@router.get("/diagnostics/storage", response_model=StorageDiagnosticsResponse)
def get_storage_diagnostics(
    _admin: User = Depends(require_admin),
) -> StorageDiagnosticsResponse:
    """Return best-effort local storage diagnostics for authorized administrators."""
    settings = get_settings()
    paths = {"chroma": PROJECT_ROOT / "data" / "chroma"}
    if not (settings.database_url or "").strip().startswith("postgresql+psycopg://"):
        paths["sqlite"] = PROJECT_ROOT / "data" / "mycodeai.db"
    statuses = collect_storage_diagnostics(paths)
    return StorageDiagnosticsResponse(
        locations=[StorageLocationOut(**asdict(s)) for s in statuses]
    )


class ResourceDiagnosticsResponse(BaseModel):
    process_memory_mb: Optional[float] = None
    system_available_memory_mb: Optional[float] = None
    status: str
    error_category: Optional[str] = None


@router.get("/diagnostics/resources", response_model=ResourceDiagnosticsResponse)
def get_resource_diagnostics(
    _admin: User = Depends(require_admin),
) -> ResourceDiagnosticsResponse:
    """Return best-effort memory diagnostics for authorized administrators."""
    res = collect_resource_diagnostics()
    return ResourceDiagnosticsResponse(**asdict(res))


class DiagnosticsOverviewResponse(BaseModel):
    storage: StorageDiagnosticsResponse
    resources: ResourceDiagnosticsResponse
    storage_error: Optional[str] = None
    resources_error: Optional[str] = None


@router.get("/diagnostics/overview", response_model=DiagnosticsOverviewResponse)
def get_diagnostics_overview(
    _admin: User = Depends(require_admin),
) -> DiagnosticsOverviewResponse:
    """Return consolidated storage and resource diagnostics for authorized administrators."""
    storage_error: Optional[str] = None
    try:
        storage_res = get_storage_diagnostics(_admin)
    except Exception:
        storage_res = StorageDiagnosticsResponse(locations=[])
        storage_error = "storage_diagnostics_failed"

    resources_error: Optional[str] = None
    try:
        resources_res = get_resource_diagnostics(_admin)
    except Exception:
        resources_res = ResourceDiagnosticsResponse(
            status="unknown",
            error_category="resource_diagnostics_failed",
        )
        resources_error = "resource_diagnostics_failed"

    return DiagnosticsOverviewResponse(
        storage=storage_res,
        resources=resources_res,
        storage_error=storage_error,
        resources_error=resources_error,
    )
