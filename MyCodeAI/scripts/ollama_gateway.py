"""Standalone local authentication gateway for Ollama behind Cloudflare Quick Tunnel."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from collections import deque
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse

GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 11435
OLLAMA_UPSTREAM = "http://127.0.0.1:11434"
MAX_BODY_BYTES = 1024 * 1024  # 1 MB
UPSTREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)


class _BoundedAdmissionGate:
    """Bounded FIFO admission gate: 1 active + 2 waiting requests."""

    def __init__(self, max_active: int = 1, max_waiting: int = 2) -> None:
        self._max_active = max_active
        self._max_waiting = max_waiting
        self._lock = asyncio.Lock()
        self._active = 0
        self._waiting: deque[asyncio.Future[None]] = deque()

    @property
    def active_count(self) -> int:
        return self._active

    @property
    def waiting_count(self) -> int:
        return len(self._waiting)

    def _handoff_or_release_locked(self) -> None:
        while self._waiting:
            fut = self._waiting.popleft()
            if not fut.done():
                fut.set_result(None)
                return
        self._active = max(0, self._active - 1)

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        async with self._lock:
            if self._active < self._max_active and not self._waiting:
                self._active += 1
                fut: asyncio.Future[None] | None = None
            elif len(self._waiting) >= self._max_waiting:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Gateway capacity is full. Please try again shortly.",
                )
            else:
                fut = asyncio.get_running_loop().create_future()
                self._waiting.append(fut)

        if fut is not None:
            try:
                await asyncio.wait_for(fut, timeout=30.0)
            except BaseException as exc:
                async with self._lock:
                    try:
                        self._waiting.remove(fut)
                    except ValueError:
                        pass
                    if fut.done() and not fut.cancelled() and fut.exception() is None:
                        self._handoff_or_release_locked()
                if isinstance(exc, asyncio.TimeoutError):
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Gateway queue wait timed out.",
                    ) from exc
                raise

        try:
            yield
        finally:
            async with self._lock:
                self._handoff_or_release_locked()


def _get_configured_token() -> str:
    token = os.environ.get("OLLAMA_GATEWAY_TOKEN", "").strip()
    if not token:
        raise RuntimeError("OLLAMA_GATEWAY_TOKEN must be set before starting the gateway.")
    return token


def _verify_bearer(request: Request, expected_token: str) -> None:
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization credentials.",
        )
    supplied = auth[len("Bearer ") :].strip()
    if not supplied or not hmac.compare_digest(supplied, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization credentials.",
        )


async def _read_bounded_json(request: Request) -> dict[str, Any]:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_BODY_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Request body exceeds 1 MB limit.",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Content-Length header.",
            ) from None

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Request body exceeds 1 MB limit.",
            )
        chunks.append(chunk)

    raw = b"".join(chunks)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload.",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="JSON body must be an object.",
        )
    return data


async def _forward_post(path: str, payload: dict[str, Any]) -> JSONResponse:
    url = f"{OLLAMA_UPSTREAM}{path}"
    try:
        async with httpx.AsyncClient(timeout=UPSTREAM_TIMEOUT) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Upstream Ollama request timed out.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Upstream Ollama service is unavailable.",
        ) from exc

    try:
        body = resp.json()
    except ValueError:
        body = {"detail": "Invalid response from upstream Ollama."}
    return JSONResponse(content=body, status_code=resp.status_code)


def create_gateway_app(token: str | None = None) -> FastAPI:
    expected_token = (token if token is not None else _get_configured_token()).strip()
    if not expected_token:
        raise RuntimeError("OLLAMA_GATEWAY_TOKEN must be set before starting the gateway.")

    gate = _BoundedAdmissionGate(max_active=1, max_waiting=2)
    app = FastAPI(title="MyCodeAI Local Ollama Gateway", docs_url=None, redoc_url=None)
    app.state.gate = gate

    @app.post("/api/chat")
    async def proxy_chat(request: Request) -> JSONResponse:
        _verify_bearer(request, expected_token)
        payload = await _read_bounded_json(request)
        if payload.get("stream") is not False:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="stream must be explicitly false.",
            )
        async with gate.slot():
            return await _forward_post("/api/chat", payload)

    @app.post("/api/embed")
    async def proxy_embed(request: Request) -> JSONResponse:
        _verify_bearer(request, expected_token)
        payload = await _read_bounded_json(request)
        if not isinstance(payload.get("model"), str) or not payload["model"].strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="model must be a non-empty string.",
            )
        inp = payload.get("input")
        if not (isinstance(inp, str) or (isinstance(inp, list) and all(isinstance(x, str) for x in inp))):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="input must be a string or list of strings.",
            )
        async with gate.slot():
            return await _forward_post("/api/embed", payload)

    return app


if __name__ == "__main__":
    uvicorn.run(create_gateway_app(), host=GATEWAY_HOST, port=GATEWAY_PORT, access_log=False)
