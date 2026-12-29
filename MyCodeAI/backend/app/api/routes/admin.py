from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_admin
from backend.app.database.connection import get_db
from backend.app.database.models import User

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminUserSummary(BaseModel):
    user_id: str
    email: str | None = None
    role: str
    is_active: bool


class UserStatusUpdateRequest(BaseModel):
    is_active: bool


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
