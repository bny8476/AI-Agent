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


@router.get("/status")
def auth_status(
    request: Request,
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
    return {
        "needs_setup": user_count == 0,
        "authenticated": user_out is not None,
        "user": user_out,
    }


@router.post("/setup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def setup_account(
    payload: AuthSetupRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AuthResponse:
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

    token = create_access_token(user.user_id, settings)
    _set_auth_cookie(response, token, settings)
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
    token = create_access_token(user.user_id, settings)
    _set_auth_cookie(response, token, settings)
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
def logout(response: Response) -> dict:
    response.delete_cookie("access_token", path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(
        user_id=current_user.user_id,
        username=current_user.username,
        email=current_user.email,
        role=current_user.role,
    )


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
