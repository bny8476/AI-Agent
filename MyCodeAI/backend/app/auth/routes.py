import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.app.auth.dependencies import get_current_user
from backend.app.auth.rate_limiter import (
    LoginRateLimiter,
    RateLimiterUnavailableError,
    RedisRateLimiter,
)
from backend.app.auth.security import create_access_token, hash_password, verify_password
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import SessionLocal, get_db
from backend.app.database.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])
_rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)
_password_change_limiter = LoginRateLimiter(max_attempts=5, window_seconds=60)


class AuthSetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    email: Optional[str] = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    user_id: str
    username: str
    email: Optional[str] = None
    role: str


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(..., min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Username cannot be empty or whitespace.")
        if len(cleaned) > 128:
            raise ValueError("Username must be at most 128 characters.")
        return cleaned


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


def _auth_cookie_secure(settings: Settings) -> bool:
    if settings.cookie_secure is not None:
        return settings.cookie_secure
    return settings.app_env.lower() == "production"


def _csrf_cookie_secure(request: Request, settings: Settings) -> bool:
    if settings.cookie_secure is not None:
        return settings.cookie_secure
    return request.url.scheme == "https"


def _set_auth_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=_auth_cookie_secure(settings),
        domain=settings.cookie_domain or None,
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


def generate_csrf_token(settings: Settings) -> str:
    nonce = secrets.token_urlsafe(32)
    msg = f"csrf:{nonce}".encode("utf-8")
    sig = hmac.new(settings.effective_jwt_secret().encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{nonce}.{sig}"


def verify_csrf_token(token: str, settings: Settings) -> bool:
    if not token or "." not in token:
        return False
    parts = token.split(".", 1)
    if len(parts) != 2:
        return False
    nonce, sig = parts
    if not nonce or not sig:
        return False
    msg = f"csrf:{nonce}".encode("utf-8")
    expected_sig = hmac.new(
        settings.effective_jwt_secret().encode("utf-8"), msg, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def _set_csrf_cookie(
    response: Response,
    request: Request,
    token: str,
    settings: Optional[Settings] = None,
) -> None:
    resolved = settings or get_settings()
    response.set_cookie(
        key="csrf_token",
        value=token,
        httponly=False,
        samesite=resolved.cookie_samesite,
        secure=_csrf_cookie_secure(request, resolved),
        domain=resolved.cookie_domain or None,
        path="/",
    )


def _delete_auth_cookies(
    response: Response,
    request: Request,
    settings: Optional[Settings] = None,
) -> None:
    resolved = settings or get_settings()
    domain = resolved.cookie_domain or None
    response.delete_cookie(
        "access_token",
        path="/",
        httponly=True,
        samesite=resolved.cookie_samesite,
        secure=_auth_cookie_secure(resolved),
        domain=domain,
    )
    response.delete_cookie(
        "csrf_token",
        path="/",
        httponly=False,
        samesite=resolved.cookie_samesite,
        secure=_csrf_cookie_secure(request, resolved),
        domain=domain,
    )


def _validate_login_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in settings.cors_origin_list:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin not allowed.",
        )


@router.get("/status")
def auth_status(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict:
    user_count = db.query(User).count()
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    user_out = None
    if token:
        try:
            from backend.app.auth.security import decode_access_token

            payload = decode_access_token(token, settings)
            uid = payload.get("sub")
            if uid:
                u = db.query(User).filter(User.user_id == uid, User.is_active.is_(True)).first()
                if u:
                    user_out = {
                        "user_id": u.user_id,
                        "username": u.username,
                        "email": u.email,
                        "role": u.role,
                    }
        except Exception:
            user_out = None
    existing_csrf = request.cookies.get("csrf_token")
    if not existing_csrf or not verify_csrf_token(existing_csrf, settings):
        _set_csrf_cookie(response, request, generate_csrf_token(settings))
    return {
        "needs_setup": user_count == 0,
        "setup_token_required": (user_count == 0) and bool((settings.setup_token or "").strip()),
        "authenticated": user_out is not None,
        "user": user_out,
    }


@router.post("/setup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def setup_account(
    payload: AuthSetupRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AuthResponse:
    _validate_login_origin(request, settings)
    if settings.deployment_mode in {"production_single", "production_multi"}:
        expected_setup = settings.setup_token.strip()
        supplied_setup = request.headers.get("x-setup-token", "").strip()
        if not expected_setup or not supplied_setup or not hmac.compare_digest(supplied_setup, expected_setup):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Valid X-Setup-Token header is required in production.",
            )
    user_count = db.query(User).count()
    if user_count > 0 and not settings.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled.",
        )

    existing = db.query(User).filter(User.username == payload.username.strip()).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists.",
        )

    user = User(
        user_id=str(uuid.uuid4())[:12],
        username=payload.username.strip(),
        email=payload.email.strip() if payload.email else None,
        password_hash=hash_password(payload.password),
        role="admin" if user_count == 0 else "user",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.user_id, settings, token_version=user.token_version)
    _set_auth_cookie(response, token, settings)
    _set_csrf_cookie(response, request, generate_csrf_token(settings))
    try:
        from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="auth.routes",
                user_id=user.user_id,
                reason_code="LOGIN_SUCCESS",
            ),
            fail_closed=False,
        )
    except Exception:
        pass
    return AuthResponse(
        access_token=token,
        user=UserOut(
            user_id=user.user_id,
            username=user.username,
            email=user.email,
            role=user.role,
        ),
    )


def _get_redis_limiter(request: Request, settings: Settings) -> Optional[RedisRateLimiter]:
    if not settings.redis_enabled:
        return None
    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate-limiting service unavailable.",
        )
    return RedisRateLimiter(redis_client, max_attempts=5, window_seconds=60)


@dataclass(frozen=True)
class AuthenticatedUserDTO:
    user_id: str
    username: str
    email: Optional[str]
    role: str
    token_version: int


@dataclass(frozen=True)
class PasswordChangeResultDTO:
    status: str
    user_id: Optional[str] = None
    token_version: Optional[int] = None


def _authenticate_user_sync(username: str, password: str) -> Optional[AuthenticatedUserDTO]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username.strip()).first()
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            return None
        return AuthenticatedUserDTO(
            user_id=user.user_id,
            username=user.username,
            email=user.email,
            role=user.role,
            token_version=user.token_version,
        )
    finally:
        db.close()


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    _validate_login_origin(request, settings)
    client_ip = request.client.host if request.client else "unknown"
    redis_limiter = _get_redis_limiter(request, settings)
    redis_key = f"mycodeai:rl:login:{client_ip}"

    try:
        limited = (
            await redis_limiter.is_limited(redis_key)
            if redis_limiter is not None
            else _rate_limiter.is_limited(client_ip)
        )
    except RateLimiterUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate-limiting service unavailable.",
        ) from exc

    if limited:
        try:
            from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

            SecurityAuditService().record_event(
                SecurityAuditRecord(
                    event_type="auth.login_rate_limited",
                    outcome="denied",
                    source="auth.routes",
                    reason_code="RATE_LIMITED",
                ),
                fail_closed=False,
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )

    user = await run_in_threadpool(_authenticate_user_sync, payload.username, payload.password)
    if user is None:
        try:
            if redis_limiter is not None:
                await redis_limiter.record_failure(redis_key)
            else:
                _rate_limiter.record_failure(client_ip)
        except RateLimiterUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication rate-limiting service unavailable.",
            ) from exc
        try:
            from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

            SecurityAuditService().record_event(
                SecurityAuditRecord(
                    event_type="auth.login_failed",
                    outcome="denied",
                    source="auth.routes",
                    reason_code="INVALID_CREDENTIALS",
                ),
                fail_closed=False,
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    try:
        if redis_limiter is not None:
            await redis_limiter.reset(redis_key)
        else:
            _rate_limiter.reset(client_ip)
    except RateLimiterUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate-limiting service unavailable.",
        ) from exc
    token = create_access_token(user.user_id, settings, token_version=user.token_version)
    _set_auth_cookie(response, token, settings)
    _set_csrf_cookie(response, request, generate_csrf_token(settings))
    try:
        from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type="auth.login_succeeded",
                outcome="success",
                source="auth.routes",
                user_id=user.user_id,
                reason_code="LOGIN_SUCCESS",
            ),
            fail_closed=False,
        )
    except Exception:
        pass
    return AuthResponse(
        access_token=token,
        user=UserOut(
            user_id=user.user_id,
            username=user.username,
            email=user.email,
            role=user.role,
        ),
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    current_user.token_version += 1
    db.add(current_user)
    db.commit()
    _delete_auth_cookies(response, request)
    try:
        from backend.app.security.audit import SecurityAuditRecord, SecurityAuditService

        SecurityAuditService().record_event(
            SecurityAuditRecord(
                event_type="auth.logout_succeeded",
                outcome="success",
                source="auth.routes",
                user_id=current_user.user_id,
                reason_code="LOGOUT_SUCCESS",
            ),
            fail_closed=False,
        )
    except Exception:
        pass
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(
        user_id=current_user.user_id,
        username=current_user.username,
        email=current_user.email,
        role=current_user.role,
    )


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


def _change_password_sync(
    user_id: str,
    current_password: str,
    new_password: str,
) -> PasswordChangeResultDTO:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.user_id == user_id, User.is_active.is_(True)).first()
        if user is None:
            return PasswordChangeResultDTO(status="not_found")
        if not verify_password(current_password, user.password_hash):
            return PasswordChangeResultDTO(status="invalid_current")
        if new_password == current_password:
            return PasswordChangeResultDTO(status="same_password")
        try:
            user.password_hash = hash_password(new_password)
            user.token_version += 1
            db.add(user)
            db.commit()
            db.refresh(user)
        except Exception:
            db.rollback()
            raise
        return PasswordChangeResultDTO(
            status="ok",
            user_id=user.user_id,
            token_version=user.token_version,
        )
    finally:
        db.close()


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    user_id = current_user.user_id
    client_ip = request.client.host if request.client else "unknown"
    limiter_key = f"{client_ip}:{user_id}"
    redis_limiter = _get_redis_limiter(request, settings)
    redis_key = f"mycodeai:rl:pwchange:{limiter_key}"

    try:
        limited = (
            await redis_limiter.is_limited(redis_key)
            if redis_limiter is not None
            else _password_change_limiter.is_limited(limiter_key)
        )
    except RateLimiterUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate-limiting service unavailable.",
        ) from exc

    if limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password change attempts. Please try again later.",
        )

    try:
        result = await run_in_threadpool(
            _change_password_sync,
            user_id,
            payload.current_password,
            payload.new_password,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update password.",
        )

    if result.status == "not_found":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    if result.status == "invalid_current":
        try:
            if redis_limiter is not None:
                await redis_limiter.record_failure(redis_key)
            else:
                _password_change_limiter.record_failure(limiter_key)
        except RateLimiterUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication rate-limiting service unavailable.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    if result.status == "same_password":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from current password.",
        )

    try:
        if redis_limiter is not None:
            await redis_limiter.reset(redis_key)
        else:
            _password_change_limiter.reset(limiter_key)
    except RateLimiterUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate-limiting service unavailable.",
        ) from exc
    new_token = create_access_token(
        result.user_id or user_id,
        settings,
        token_version=int(result.token_version or 1),
    )
    _set_auth_cookie(response, new_token, settings)
    return {"status": "password_changed"}


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(..., min_length=1, max_length=128)


def cleanup_user_account(user_id: str, db: Session) -> tuple[bool, str]:
    """Idempotently clean up terminal sessions, ChromaDB records, and SQLite rows for user_id."""
    try:
        from backend.app.api.routes.terminal import get_terminal_manager

        tm = get_terminal_manager()
        for sess in tm.list_sessions(owner_id=user_id):
            tm.stop_session(sess.session_id, owner_id=user_id)
            tm.close_session(sess.session_id, owner_id=user_id)
    except Exception:
        return False, "terminal_cleanup_pending"

    try:
        from backend.app.rag.vector_store import CODE_COLLECTION, DOCUMENTS_COLLECTION, VectorStore

        vs = VectorStore()
        for col_name in (DOCUMENTS_COLLECTION, CODE_COLLECTION):
            ids = vs.list_record_ids(col_name, user_id=user_id)
            if ids:
                vs.delete_by_ids(col_name, user_id=user_id, ids=ids)
    except Exception:
        return False, "chromadb_cleanup_pending"

    try:
        from backend.app.database.models import (
            CommandApproval,
            Conversation,
            Message,
            MessageBranch,
            Project,
            RAGActiveVersion,
            RAGDocument,
            UserSetting,
        )

        conv_ids = [
            row[0]
            for row in db.query(Conversation.conversation_id).filter(Conversation.user_id == user_id).all()
        ]
        if conv_ids:
            msg_ids = [
                row[0]
                for row in db.query(Message.message_id).filter(Message.conversation_id.in_(conv_ids)).all()
            ]
            if msg_ids:
                db.query(MessageBranch).filter(MessageBranch.message_id.in_(msg_ids)).delete(
                    synchronize_session=False
                )
            db.query(Message).filter(Message.conversation_id.in_(conv_ids)).delete(
                synchronize_session=False
            )
        db.query(Conversation).filter(Conversation.user_id == user_id).delete(synchronize_session=False)
        db.query(RAGDocument).filter(RAGDocument.user_id == user_id).delete(synchronize_session=False)
        db.query(RAGActiveVersion).filter(RAGActiveVersion.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(CommandApproval).filter(CommandApproval.owner_id == user_id).delete(
            synchronize_session=False
        )
        db.query(Project).filter(Project.user_id == user_id).delete(synchronize_session=False)
        db.query(UserSetting).filter(UserSetting.user_id == user_id).delete(synchronize_session=False)
        db.query(User).filter(User.user_id == user_id).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
        return False, "database_cleanup_pending"

    return True, "account_deleted"


@router.delete("/me")
def delete_me(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    if current_user.deletion_requested_at is not None:
        _delete_auth_cookies(response, request)
        return {"status": "deletion_pending"}

    current_user.is_active = False
    current_user.token_version += 1
    current_user.deletion_requested_at = datetime.now(timezone.utc)
    db.add(current_user)
    db.commit()

    ok, reason = cleanup_user_account(current_user.user_id, db)
    _delete_auth_cookies(response, request)
    if not ok:
        from fastapi.responses import JSONResponse

        res = JSONResponse({"status": "deletion_pending", "detail": reason}, status_code=202)
        _delete_auth_cookies(res, request)
        return res
    return {"status": "account_deleted"}


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    conflict = (
        db.query(User)
        .filter(User.username == payload.username, User.user_id != current_user.user_id)
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username is already taken",
        )
    current_user.username = payload.username
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return UserOut(
        user_id=current_user.user_id,
        username=current_user.username,
        email=current_user.email,
        role=current_user.role,
    )
