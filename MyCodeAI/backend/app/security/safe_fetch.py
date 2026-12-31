"""Pinned-IP outbound HTTP fetch helper with SSRF and origin-isolation protections."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any, Mapping, Optional
from urllib.parse import urlparse, urlunparse

import httpx

from backend.app.security.url_validator import (
    ResolverFn,
    URLValidationError,
    validate_outbound_url,
)

_FORBIDDEN_CALLER_HEADERS = frozenset(
    {"host", "proxy-authorization", "connection", "transfer-encoding", "content-length"}
)


class SafeFetchError(RuntimeError):
    """Raised when an outbound safe_fetch request is blocked or fails safely."""


@dataclass(frozen=True)
class SafeFetchResponse:
    """Bounded response returned by safe_fetch."""

    status_code: int
    headers: dict[str, str]
    body: bytes
    pinned_ip: str
    hostname: str


def _format_ip_authority(ip_str: str, port: int) -> str:
    addr = ipaddress.ip_address(ip_str)
    host_part = f"[{ip_str}]" if isinstance(addr, ipaddress.IPv6Address) else ip_str
    return f"{host_part}:{port}"


def _format_host_header(hostname: str, scheme: str, port: int) -> str:
    default_port = 443 if scheme == "https" else 80
    return hostname if port == default_port else f"{hostname}:{port}"


async def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Mapping[str, str]] = None,
    timeout_seconds: float = 10.0,
    max_response_bytes: int = 1_048_576,
    allow_http: bool = False,
    allowed_ports: Optional[set[int]] = None,
    resolver: Optional[ResolverFn] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> SafeFetchResponse:
    """Fetch an outbound URL by pinning TCP connection to a validated public IP."""
    if method.upper() != "GET":
        raise SafeFetchError(f"Unsupported HTTP method '{method}'. Only GET is permitted.")

    if headers:
        for key in headers:
            if key.lower() in _FORBIDDEN_CALLER_HEADERS:
                raise SafeFetchError(f"Caller-controlled header '{key}' is not permitted.")

    try:
        validated = validate_outbound_url(
            url,
            allow_http=allow_http,
            allowed_ports=allowed_ports,
            allow_redirects=False,
            resolver=resolver,
        )
    except URLValidationError as exc:
        raise SafeFetchError(str(exc)) from exc

    pinned_ip = validated.resolved_addresses[0]
    parsed = urlparse(validated.normalized_url)
    pinned_netloc = _format_ip_authority(pinned_ip, validated.port)
    pinned_url = urlunparse(
        (
            validated.scheme,
            pinned_netloc,
            parsed.path or "/",
            parsed.params,
            parsed.query,
            "",
        )
    )

    req_headers: dict[str, str] = {}
    if headers:
        req_headers.update({k: v for k, v in headers.items()})
    req_headers["Host"] = _format_host_header(
        validated.hostname, validated.scheme, validated.port
    )

    timeout = httpx.Timeout(timeout_seconds)
    # One-request client lifecycle with trust_env=False and follow_redirects=False:
    # prevents cross-origin keep-alive reuse, env proxy bypass, and unvalidated redirects.
    client_kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": False,
        "trust_env": False,
        "verify": True,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            async with client.stream(
                "GET",
                pinned_url,
                headers=req_headers,
                extensions={"sni_hostname": validated.hostname},
            ) as resp:
                if 300 <= resp.status_code < 400:
                    raise SafeFetchError(
                        f"Redirects are disabled (received HTTP {resp.status_code})."
                    )

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_response_bytes:
                        raise SafeFetchError(
                            f"Response exceeded maximum allowed size of {max_response_bytes} bytes."
                        )
                    chunks.append(chunk)

                return SafeFetchResponse(
                    status_code=resp.status_code,
                    headers=dict(resp.headers),
                    body=b"".join(chunks),
                    pinned_ip=pinned_ip,
                    hostname=validated.hostname,
                )
    except SafeFetchError:
        raise
    except httpx.TimeoutException as exc:
        raise SafeFetchError("Outbound request timed out.") from exc
    except httpx.HTTPError as exc:
        raise SafeFetchError("Outbound HTTP request failed.") from exc
