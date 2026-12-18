import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from backend.app.api.routes.chat import router as chat_router
from backend.app.api.routes.codex import router as codex_router
from backend.app.api.routes.conversations import router as conversations_router
from backend.app.api.routes.projects import router as projects_router
from backend.app.api.routes.rag import router as rag_router
from backend.app.api.routes.search import router as search_router
from backend.app.api.routes.terminal import router as terminal_router
from backend.app.auth.routes import router as auth_router
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.repositories.project_repository import ProjectRepository
from backend.app.database.connection import init_db

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app() -> FastAPI:
    init_db()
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
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="MyCodeAI — Codebase-Aware AI Coding Agent (Phase 1)",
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

    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(codex_router)
    app.include_router(conversations_router)
    app.include_router(projects_router)
    app.include_router(rag_router)
    app.include_router(search_router)
    app.include_router(terminal_router)
    return app


app = create_app()
