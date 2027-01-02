import jwt
from fastapi import Cookie, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.auth.security import decode_access_token
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import get_db
from backend.app.database.models import User
from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

_bearer_scheme = HTTPBearer(auto_error=False)


def _record_auth_audit(
    *,
    event_type: str,
    outcome: str,
    reason_code: str,
    user_id: str | None = None,
) -> None:
    try:
        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type=event_type,
                outcome=outcome,
                source="auth.dependencies",
                user_id=user_id,
                reason_code=reason_code,
            ),
            fail_closed=False,
        )
    except Exception:
        pass


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    access_token_cookie: str | None = Cookie(default=None, alias="access_token"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials if credentials else access_token_cookie
    if not token:
        _record_auth_audit(
            event_type="auth.access_denied",
            outcome="denied",
            reason_code="MISSING_TOKEN",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(token, settings)
        user_id = payload.get("sub")
        if not user_id:
            _record_auth_audit(
                event_type="auth.token_invalid",
                outcome="denied",
                reason_code="INVALID_TOKEN",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token",
            )
    except jwt.ExpiredSignatureError as exc:
        _record_auth_audit(
            event_type="auth.token_invalid",
            outcome="denied",
            reason_code="EXPIRED_TOKEN",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired",
        ) from exc
    except jwt.InvalidTokenError as exc:
        _record_auth_audit(
            event_type="auth.token_invalid",
            outcome="denied",
            reason_code="INVALID_TOKEN",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        ) from exc

    tv = payload.get("tv")
    if isinstance(tv, bool) or not isinstance(tv, int) or tv < 1:
        _record_auth_audit(
            event_type="auth.token_invalid",
            outcome="denied",
            reason_code="INVALID_TOKEN",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    user = db.query(User).filter(User.user_id == user_id, User.is_active.is_(True)).first()
    if user is None or user.token_version != tv:
        _record_auth_audit(
            event_type="auth.token_invalid",
            outcome="denied",
            reason_code="INACTIVE_OR_REVOKED_USER",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        _record_auth_audit(
            event_type="auth.admin_denied",
            outcome="denied",
            reason_code="ADMIN_ROLE_REQUIRED",
            user_id=current_user.user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return current_user
