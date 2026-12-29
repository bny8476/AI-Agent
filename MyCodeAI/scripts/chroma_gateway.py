"""Authenticated loopback-only gateway for local ChromaDB 1.5.9."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import FrozenSet, Tuple

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response

logger = logging.getLogger("chroma_gateway")

GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 11436
UPSTREAM_BASE_URL = "http://127.0.0.1:8000"

MAX_BODY_BYTES = 1024 * 1024  # 1 MiB
MAX_ACTIVE_REQUESTS = 1
MAX_WAITING_REQUESTS = 2
QUEUE_TIMEOUT_SECONDS = 30.0

UPSTREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)

ALLOWED_TENANT = "default_tenant"
ALLOWED_DATABASE = "default_database"
ALLOWED_COLLECTION_NAMES: FrozenSet[str] = frozenset({"rag_documents", "rag_code"})
ALLOWED_COLLECTION_UUIDS: FrozenSet[str] = frozenset(
    {
        "0ac27c18-7e28-4388-a865-6a86f4690d98",  # rag_documents
        "2375c12d-52c1-4227-9cb4-38fbb77930f4",  # rag_code
    }
)
ALLOWED_COLLECTION_LOOKUPS: FrozenSet[str] = ALLOWED_COLLECTION_NAMES | ALLOWED_COLLECTION_UUIDS

HOP_BY_HOP_HEADERS: FrozenSet[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)

_BAD_PERCENT_RE = re.compile(r"%(?![0-9a-fA-F]{2})")
_ENCODED_SEP_RE = re.compile(r"%2[fF]|%5[cC]")


class _BoundedAdmissionGate:
    """Bounded concurrency gate with active + waiting limits and drain support."""

    def __init__(self, max_active: int = MAX_ACTIVE_REQUESTS, max_waiting: int = MAX_WAITING_REQUESTS) -> None:
        self._max_active = max_active
        self._max_waiting = max_waiting
        self._active = 0
        self._waiting = 0
        self._draining = False
        self._cond = asyncio.Condition()

    @property
    def active(self) -> int:
        return self._active

    @property
    def is_draining(self) -> bool:
        return self._draining

    async def acquire(self, timeout: float = QUEUE_TIMEOUT_SECONDS) -> None:
        async with self._cond:
            if self._draining:
                raise HTTPException(status_code=503, detail="Gateway is draining.")
            if self._active < self._max_active:
                self._active += 1
                return
            if self._waiting >= self._max_waiting:
                raise HTTPException(status_code=503, detail="Gateway queue full.")
            self._waiting += 1
            try:
                await asyncio.wait_for(
                    self._cond.wait_for(lambda: self._draining or self._active < self._max_active),
                    timeout=timeout,
                )
                if self._draining:
                    raise HTTPException(status_code=503, detail="Gateway is draining.")
                self._active += 1
            except asyncio.TimeoutError as exc:
                raise HTTPException(status_code=503, detail="Gateway queue timeout.") from exc
            finally:
                self._waiting -= 1

    async def release(self) -> None:
        async with self._cond:
            if self._active > 0:
                self._active -= 1
            self._cond.notify_all()

    async def drain(self, timeout: float = 10.0) -> bool:
        """Enter permanent draining state and wait for active requests to finish."""
        async with self._cond:
            self._draining = True
            self._cond.notify_all()
            if self._active == 0:
                return True
            try:
                await asyncio.wait_for(
                    self._cond.wait_for(lambda: self._active == 0),
                    timeout=timeout,
                )
                return True
            except asyncio.TimeoutError:
                return False


def _get_required_token() -> str:
    token = os.environ.get("CHROMA_AUTH_TOKEN", "").strip()
    if not token:
        raise RuntimeError("CHROMA_AUTH_TOKEN must be set and non-empty.")
    return token


def _verify_bearer(request: Request, expected_token: str) -> None:
    auth = request.headers.get("authorization")
    if not auth:
        raise HTTPException(status_code=401, detail="Missing Authorization header.")
    parts = auth.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise HTTPException(status_code=401, detail="Invalid Authorization header.")
    if not hmac.compare_digest(parts[1], expected_token):
        raise HTTPException(status_code=401, detail="Invalid token.")


def _validate_and_match_route(method: str, raw_path: str) -> Tuple[str, str]:
    """Validate raw_path strictly against the minimum-privilege ChromaDB 1.5.9 allowlist."""
    if _BAD_PERCENT_RE.search(raw_path) or _ENCODED_SEP_RE.search(raw_path):
        raise HTTPException(status_code=403, detail="Forbidden path encoding.")
    if "//" in raw_path or "\\" in raw_path:
        raise HTTPException(status_code=403, detail="Malformed path.")

    segments = [s for s in raw_path.split("/") if s]
    if ".." in segments or "." in segments:
        raise HTTPException(status_code=403, detail="Path traversal forbidden.")

    if len(segments) < 3 or segments[0] != "api" or segments[1] != "v2":
        raise HTTPException(status_code=403, detail="Forbidden API route.")

    # /api/v2/heartbeat | /api/v2/version | /api/v2/pre-flight-checks
    if len(segments) == 3 and segments[2] in {"heartbeat", "version", "pre-flight-checks"}:
        if method != "GET":
            raise HTTPException(status_code=405, detail="Method not allowed.")
        return method, raw_path

    # /api/v2/tenants/default_tenant
    if len(segments) == 4 and segments[2] == "tenants" and segments[3] == ALLOWED_TENANT:
        if method != "GET":
            raise HTTPException(status_code=405, detail="Method not allowed.")
        return method, raw_path

    # /api/v2/tenants/default_tenant/databases/default_database
    if (
        len(segments) == 6
        and segments[2] == "tenants"
        and segments[3] == ALLOWED_TENANT
        and segments[4] == "databases"
        and segments[5] == ALLOWED_DATABASE
    ):
        if method != "GET":
            raise HTTPException(status_code=405, detail="Method not allowed.")
        return method, raw_path

    # Collection-level routes
    if (
        len(segments) in {8, 9}
        and segments[2] == "tenants"
        and segments[3] == ALLOWED_TENANT
        and segments[4] == "databases"
        and segments[5] == ALLOWED_DATABASE
        and segments[6] == "collections"
    ):
        col_id = segments[7]
        if len(segments) == 8:
            if col_id not in ALLOWED_COLLECTION_LOOKUPS:
                raise HTTPException(status_code=403, detail="Forbidden collection.")
            if method != "GET":
                raise HTTPException(status_code=405, detail="Method not allowed.")
            return method, raw_path

        action = segments[8]
        if col_id not in ALLOWED_COLLECTION_UUIDS:
            raise HTTPException(status_code=403, detail="Forbidden collection UUID.")
        if action == "count":
            if method != "GET":
                raise HTTPException(status_code=405, detail="Method not allowed.")
            return method, raw_path
        if action in {"get", "query", "upsert", "delete"}:
            if method != "POST":
                raise HTTPException(status_code=405, detail="Method not allowed.")
            return method, raw_path

    raise HTTPException(status_code=403, detail="Forbidden route.")


async def _read_bounded_body(request: Request) -> bytes:
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="Request body too large.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid Content-Length.") from exc

    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Request body too large.")
        chunks.append(chunk)
    return b"".join(chunks)


def _filter_upstream_headers(request: Request) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in request.headers.items():
        kl = k.lower()
        if kl in HOP_BY_HOP_HEADERS or kl in {"authorization", "host", "content-length"}:
            continue
        out[k] = v
    return out


@asynccontextmanager
async def _lifespan(fastapi_app: FastAPI):
    _get_required_token()
    fastapi_app.state.gate = _BoundedAdmissionGate()
    fastapi_app.state.client = httpx.AsyncClient(
        base_url=UPSTREAM_BASE_URL,
        timeout=UPSTREAM_TIMEOUT,
    )
    try:
        yield
    finally:
        await fastapi_app.state.client.aclose()


app = FastAPI(title="MyCodeAI ChromaDB Gateway", lifespan=_lifespan)


@app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def proxy_chroma(request: Request, full_path: str) -> Response:
    expected_token = _get_required_token()
    _verify_bearer(request, expected_token)

    raw_path = request.scope.get("raw_path", b"").decode("latin-1") or request.url.path
    method, validated_path = _validate_and_match_route(request.method.upper(), raw_path)

    body = await _read_bounded_body(request) if method == "POST" else b""
    headers = _filter_upstream_headers(request)

    gate: _BoundedAdmissionGate = getattr(request.app.state, "gate", None) or _BoundedAdmissionGate()
    await gate.acquire()
    try:
        client: httpx.AsyncClient = request.app.state.client
        upstream_resp = await client.request(
            method=method,
            url=validated_path,
            params=request.query_params,
            content=body if method == "POST" else None,
            headers=headers,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Upstream ChromaDB timeout.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Upstream ChromaDB error.") from exc
    finally:
        await gate.release()

    resp_headers = {
        k: v
        for k, v in upstream_resp.headers.items()
        if k.lower() not in HOP_BY_HOP_HEADERS and k.lower() != "content-length"
    }
    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
    )


if __name__ == "__main__":
    _get_required_token()
    uvicorn.run(app, host=GATEWAY_HOST, port=GATEWAY_PORT)
