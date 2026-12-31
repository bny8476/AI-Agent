import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.routes.admin import router as admin_router
from backend.app.api.routes.chat import router as chat_router
from backend.app.api.routes.codex import router as codex_router
from backend.app.api.routes.conversations import router as conversations_router
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.projects import router as projects_router
from backend.app.api.routes.rag import router as rag_router
from backend.app.api.routes.search import router as search_router
from backend.app.api.routes.terminal import router as terminal_router
from backend.app.auth.routes import router as auth_router
from backend.app.auth.routes import verify_csrf_token
from backend.app.config.settings import get_settings
from backend.app.core.quiescence import (
    WriteQuiescenceController,
    create_maintenance_router,
    install_quiescence_middleware,
)
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.repositories.project_repository import ProjectRepository

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app() -> FastAPI:
    init_db()
    try:
        from backend.app.auth.routes import cleanup_user_account
        from backend.app.database.models import User

        recovery_db = SessionLocal()
        try:
            pending_users = recovery_db.query(User).filter(User.deletion_requested_at.isnot(None)).all()
            for pending_user in pending_users:
                cleanup_user_account(pending_user.user_id, recovery_db)
        finally:
            recovery_db.close()
    except Exception:
        pass
    legacy_json = Path(__file__).resolve().parents[2] / "data" / "projects" / "projects.json"
    if legacy_json.exists():
        backup = legacy_json.with_suffix(".json.bak")
        if not backup.exists():
            backup.write_bytes(legacy_json.read_bytes())
        db = SessionLocal()
        try:
            ProjectRepository(db).migrate_from_json(legacy_json, default_owner_id="local-user")
        finally:
            db.close()
    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        app_settings = get_settings()
        fastapi_app.state.redis = None
        fastapi_app.state.ollama_chat_client = None
        fastapi_app.state.ollama_embed_client = None
        fastapi_app.state.ollama_embed_limiter = None
        if app_settings.redis_enabled:
            try:
                import redis.asyncio as aioredis
            except ImportError as exc:
                raise RuntimeError(
                    "REDIS_ENABLED=true requires the 'redis' package to be installed."
                ) from exc
            client = aioredis.from_url(
                app_settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
            try:
                await asyncio.wait_for(client.ping(), timeout=2.0)
            except Exception as exc:
                await client.aclose()
                raise RuntimeError("Failed to connect to Redis during startup.") from exc
            fastapi_app.state.redis = client
        import httpx

        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
        fastapi_app.state.ollama_chat_client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0),
            limits=limits,
        )
        fastapi_app.state.ollama_embed_client = httpx.AsyncClient(
            timeout=30.0,
            limits=limits,
        )
        from backend.app.rag.embeddings import EmbeddingConcurrencyLimiter

        fastapi_app.state.ollama_embed_limiter = EmbeddingConcurrencyLimiter(
            max_active=1,
            max_waiting=2,
            wait_timeout_seconds=10.0,
        )
        app_exc: BaseException | None = None
        try:
            yield
        except BaseException as exc:
            app_exc = exc
            raise
        finally:
            fastapi_app.state.ollama_embed_limiter = None
            cleanup_errors: list[Exception] = []
            cancelled_exc: asyncio.CancelledError | None = None
            for attr in ("ollama_chat_client", "ollama_embed_client", "redis"):
                resource = getattr(fastapi_app.state, attr, None)
                setattr(fastapi_app.state, attr, None)
                if resource is not None:
                    try:
                        await resource.aclose()
                    except asyncio.CancelledError as exc:
                        if cancelled_exc is None:
                            cancelled_exc = exc
                    except Exception as exc:
                        cleanup_errors.append(exc)
            if app_exc is not None:
                for exc in cleanup_errors:
                    app_exc.add_note(f"Lifespan cleanup failure: {type(exc).__name__}")
                if cancelled_exc is not None:
                    raise cancelled_exc
            elif cancelled_exc is not None:
                for exc in cleanup_errors:
                    cancelled_exc.add_note(f"Lifespan cleanup failure: {type(exc).__name__}")
                raise cancelled_exc
            elif len(cleanup_errors) == 1:
                raise cleanup_errors[0]
            elif len(cleanup_errors) > 1:
                raise ExceptionGroup("Lifespan resource cleanup failed", cleanup_errors)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="MyCodeAI — Codebase-Aware AI Coding Agent (Phase 1)",
        lifespan=lifespan,
    )

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_host_list,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def csrf_and_security_headers_middleware(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            path = request.url.path
            if path not in {"/api/auth/login", "/api/auth/setup"}:
                if request.cookies.get("access_token"):
                    csrf_cookie = request.cookies.get("csrf_token") or ""
                    csrf_header = request.headers.get("x-csrf-token") or ""
                    if (
                        not csrf_cookie
                        or not csrf_header
                        or not hmac.compare_digest(csrf_cookie, csrf_header)
                        or not verify_csrf_token(csrf_cookie, settings)
                    ):
                        response = JSONResponse(
                            {"detail": "CSRF validation failed."},
                            status_code=403,
                        )
                        response.headers["X-Content-Type-Options"] = "nosniff"
                        response.headers["X-Frame-Options"] = "DENY"
                        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                        response.headers["Permissions-Policy"] = (
                            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=()"
                        )
                        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                        if request.url.scheme == "https":
                            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                        return response

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), bluetooth=()"
        )
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    app.include_router(admin_router)
    app.include_router(auth_router)
    app.include_router(health_router)
    app.include_router(chat_router)
    app.include_router(codex_router)
    app.include_router(conversations_router)
    app.include_router(projects_router)
    app.include_router(rag_router)
    app.include_router(search_router)
    app.include_router(terminal_router)

    quiescence_controller = WriteQuiescenceController()
    app.state.quiescence_controller = quiescence_controller
    install_quiescence_middleware(app, quiescence_controller)
    app.include_router(create_maintenance_router(quiescence_controller))
    return app


app = create_app()
