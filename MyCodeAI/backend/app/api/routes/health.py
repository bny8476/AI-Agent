"""Liveness (/api/health) and readiness (/api/ready) endpoints."""

from __future__ import annotations

import asyncio
import time

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal

router = APIRouter(prefix="/api", tags=["health"])

_ollama_cache: dict[str, object] = {"checked_at": 0.0, "ok": False}


def reset_readiness_cache() -> None:
    _ollama_cache["checked_at"] = 0.0
    _ollama_cache["ok"] = False


def _check_db_sync() -> bool:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return True
    finally:
        db.close()


def _check_chroma_sync() -> bool:
    from backend.app.rag.vector_store import ChromaVectorStore

    vs = ChromaVectorStore()
    vs._client.heartbeat()
    return True


async def _check_ollama(base_url: str, timeout_seconds: float, cache_seconds: int) -> bool:
    now = time.monotonic()
    checked_at = float(_ollama_cache["checked_at"])
    if checked_at > 0.0 and (now - checked_at) < cache_seconds:
        return bool(_ollama_cache["ok"])

    ok = False
    try:
        url = f"{base_url.rstrip('/')}/api/tags"
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.get(url)
            ok = resp.status_code < 500
    except Exception:
        ok = False

    _ollama_cache["checked_at"] = now
    _ollama_cache["ok"] = ok
    return ok


@router.get("/health")
async def health_liveness() -> dict[str, str]:
    """Process-only liveness check."""
    return {"status": "ok", "app_name": get_settings().app_name}


@router.get("/ready")
async def health_readiness():
    """Readiness check: 503 if DB or ChromaDB fails; 200 with degraded=true if Ollama is down."""
    settings = get_settings()
    try:
        db_ok = await asyncio.to_thread(_check_db_sync)
        chroma_ok = await asyncio.to_thread(_check_chroma_sync)
    except Exception:
        return JSONResponse({"status": "not_ready"}, status_code=503)

    if not db_ok or not chroma_ok:
        return JSONResponse({"status": "not_ready"}, status_code=503)

    ollama_ok = await _check_ollama(
        settings.llm_base_url,
        settings.ready_ollama_timeout_seconds,
        settings.ready_ollama_cache_seconds,
    )
    return {"status": "ready", "degraded": not ollama_ok}
