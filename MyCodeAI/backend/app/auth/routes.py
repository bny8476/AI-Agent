from datetime import datetime, timezone
import hashlib
import hmac
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import get_current_user
from backend.app.auth.rate_limiter import LoginRateLimiter
from backend.app.auth.security import create_access_token, hash_password, verify_password
from backend.app.config.settings import Settings, get_settings
from backend.app.database.connection import get_db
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


def _set_auth_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env.lower() == "production",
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


def _set_csrf_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key="csrf_token",
        value=token,
        httponly=False,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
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
    return AuthResponse(
        access_token=token,
        user=UserOut(
            user_id=user.user_id,
            username=user.username,
            email=user.email,
            role=user.role,
        ),
    )


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AuthResponse:
    _validate_login_origin(request, settings)
    client_ip = request.client.host if request.client else "unknown"
    if _rate_limiter.is_limited(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )

    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        _rate_limiter.record_failure(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    _rate_limiter.reset(client_ip)
    token = create_access_token(user.user_id, settings, token_version=user.token_version)
    _set_auth_cookie(response, token, settings)
    _set_csrf_cookie(response, request, generate_csrf_token(settings))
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
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https")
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


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    limiter_key = f"{client_ip}:{current_user.user_id}"
    if _password_change_limiter.is_limited(limiter_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password change attempts. Please try again later.",
        )

    if not verify_password(payload.current_password, current_user.password_hash):
        _password_change_limiter.record_failure(limiter_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from current password.",
        )

    try:
        current_user.password_hash = hash_password(payload.new_password)
        current_user.token_version += 1
        db.add(current_user)
        db.commit()
        db.refresh(current_user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update password.",
        )

    _password_change_limiter.reset(limiter_key)
    new_token = create_access_token(
        current_user.user_id,
        settings,
        token_version=current_user.token_version,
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
        response.delete_cookie("access_token", path="/")
        response.delete_cookie(
            "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
        )
        return {"status": "deletion_pending"}

    current_user.is_active = False
    current_user.token_version += 1
    current_user.deletion_requested_at = datetime.now(timezone.utc)
    db.add(current_user)
    db.commit()

    ok, reason = cleanup_user_account(current_user.user_id, db)
    response.delete_cookie("access_token", path="/")
    response.delete_cookie(
        "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
    )
    if not ok:
        from fastapi.responses import JSONResponse

        res = JSONResponse({"status": "deletion_pending", "detail": reason}, status_code=202)
        res.delete_cookie("access_token", path="/")
        res.delete_cookie(
            "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
        )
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


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    limiter_key = f"{client_ip}:{current_user.user_id}"
    if _password_change_limiter.is_limited(limiter_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password change attempts. Please try again later.",
        )

    if not verify_password(payload.current_password, current_user.password_hash):
        _password_change_limiter.record_failure(limiter_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from current password.",
        )

    try:
        current_user.password_hash = hash_password(payload.new_password)
        current_user.token_version += 1
        db.add(current_user)
        db.commit()
        db.refresh(current_user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update password.",
        )

    _password_change_limiter.reset(limiter_key)
    new_token = create_access_token(
        current_user.user_id,
        settings,
        token_version=current_user.token_version,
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
        response.delete_cookie("access_token", path="/")
        response.delete_cookie(
            "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
        )
        return {"status": "deletion_pending"}

    current_user.is_active = False
    current_user.token_version += 1
    current_user.deletion_requested_at = datetime.now(timezone.utc)
    db.add(current_user)
    db.commit()

    ok, reason = cleanup_user_account(current_user.user_id, db)
    response.delete_cookie("access_token", path="/")
    response.delete_cookie(
        "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
    )
    if not ok:
        from fastapi.responses import JSONResponse

        res = JSONResponse({"status": "deletion_pending", "detail": reason}, status_code=202)
        res.delete_cookie("access_token", path="/")
        res.delete_cookie(
            "csrf_token", path="/", samesite="lax", secure=request.url.scheme == "https"
        )
        return res
    return {"status": "account_deleted"}
