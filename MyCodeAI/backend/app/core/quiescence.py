"""Application-level write-quiescence controller and FastAPI middleware/control router."""

from __future__ import annotations

import asyncio
import hmac
import os
from typing import Awaitable, Callable

from fastapi import APIRouter, Header, HTTPException, Request, Response

SAFE_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
EXEMPT_PATHS = frozenset({"/api/health", "/api/ready", "/_internal/quiesce", "/_internal/resume"})
STORAGE_SENSITIVE_GET_PREFIXES = (
    "/api/conversations",
    "/api/projects",
    "/api/rag",
    "/api/admin",
    "/api/codex",
)


class WriteQuiescenceController:
    """Tracks active storage-sensitive requests and coordinates bounded draining."""

    def __init__(self) -> None:
        self._quiescing = False
        self._draining_in_progress = False
        self._active_writes = 0
        self._cond = asyncio.Condition()

    @property
    def is_quiescing(self) -> bool:
        return self._quiescing

    @property
    def active_writes(self) -> int:
        return self._active_writes

    async def try_enter_write(self) -> bool:
        async with self._cond:
            if self._quiescing:
                return False
            self._active_writes += 1
            return True

    async def exit_write(self) -> None:
        async with self._cond:
            if self._active_writes > 0:
                self._active_writes -= 1
            if self._active_writes == 0:
                self._cond.notify_all()

    async def begin_quiescence(self) -> None:
        async with self._cond:
            self._quiescing = True

    async def drain(self, timeout: float = 10.0) -> bool:
        async with self._cond:
            self._quiescing = True
            self._draining_in_progress = True
            try:
                if self._active_writes == 0:
                    return True
                try:
                    await asyncio.wait_for(
                        self._cond.wait_for(lambda: self._active_writes == 0),
                        timeout=timeout,
                    )
                    return True
                except asyncio.TimeoutError:
                    return False
            finally:
                self._draining_in_progress = False

    async def resume(self) -> None:
        async with self._cond:
            if self._draining_in_progress:
                raise RuntimeError("Cannot resume while drain is in progress")
            self._quiescing = False
            self._cond.notify_all()


def install_quiescence_middleware(app: object, controller: WriteQuiescenceController) -> None:
    """Register write-quiescence middleware on a FastAPI application."""

    @app.middleware("http")  # type: ignore[attr-defined]
    async def _quiescence_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path in EXEMPT_PATHS:
            return await call_next(request)
        is_storage_get = request.method in SAFE_READ_METHODS and any(
            request.url.path.startswith(p) for p in STORAGE_SENSITIVE_GET_PREFIXES
        )
        if request.method in SAFE_READ_METHODS and not is_storage_get:
            return await call_next(request)

        entered = await controller.try_enter_write()
        if not entered:
            return Response(
                content='{"detail":"Service is quiescing for backup."}',
                status_code=503,
                media_type="application/json",
            )
        try:
            return await call_next(request)
        finally:
            await controller.exit_write()


def create_maintenance_router(
    controller: WriteQuiescenceController,
    token_env_var: str = "MAINTENANCE_AUTH_TOKEN",
) -> APIRouter:
    """Create a loopback-authenticated internal maintenance router."""
    router = APIRouter(prefix="/_internal", include_in_schema=False)

    def _verify_local_auth(request: Request, authorization: str | None) -> None:
        client_host = request.client.host if request.client else ""
        if client_host not in {"127.0.0.1", "::1", "testclient"}:
            raise HTTPException(status_code=403, detail="Loopback access only.")
        expected = os.environ.get(token_env_var, "").strip()
        if not expected or not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Unauthorized.")
        provided = authorization[len("Bearer ") :].strip()
        if not hmac.compare_digest(provided, expected):
            raise HTTPException(status_code=401, detail="Unauthorized.")

    @router.post("/quiesce")
    async def quiesce_endpoint(
        request: Request,
        timeout: float = 10.0,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _verify_local_auth(request, authorization)
        drained = await controller.drain(timeout=timeout)
        if not drained:
            raise HTTPException(status_code=504, detail="Active writes did not drain in time.")
        return {"status": "drained", "quiescing": controller.is_quiescing, "active_writes": 0}

    @router.post("/resume")
    async def resume_endpoint(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _verify_local_auth(request, authorization)
        await controller.resume()
        return {"status": "active", "quiescing": controller.is_quiescing}

    return router
