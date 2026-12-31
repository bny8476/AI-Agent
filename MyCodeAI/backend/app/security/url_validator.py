"""Fail-closed outbound URL validation primitive for SSRF prevention."""

from __future__ import annotations

import ipaddress
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from typing import Callable, Iterable, Optional
from urllib.parse import urlparse


class URLValidationError(ValueError):
    """Raised when an outbound URL fails SSRF or structural validation.

    Never includes credentials, query strings, or full URLs.
    """


@dataclass(frozen=True)
class URLValidationResult:
    """Validated outbound URL metadata."""

    normalized_url: str
    scheme: str
    hostname: str
    port: int
    resolved_addresses: tuple[str, ...]
    follow_redirects: bool = False


ResolverFn = Callable[[str, int], Iterable[str]]


def _is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IP address."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    return bool(
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


_DNS_MAX_WORKERS = 4
_DNS_ADMISSION_TIMEOUT_SECONDS = 0.25
_dns_semaphore = threading.BoundedSemaphore(_DNS_MAX_WORKERS)
_dns_executor = ThreadPoolExecutor(
    max_workers=_DNS_MAX_WORKERS,
    thread_name_prefix="ssrf-dns",
)


def _default_resolve(hostname: str, port: int, timeout_seconds: float) -> list[str]:
    if not _dns_semaphore.acquire(timeout=_DNS_ADMISSION_TIMEOUT_SECONDS):
        raise URLValidationError("DNS resolver capacity exhausted.")

    def _lookup() -> list[str]:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        return list(dict.fromkeys(str(info[4][0]) for info in infos if info[4]))

    try:
        future = _dns_executor.submit(_lookup)
    except Exception as exc:
        _dns_semaphore.release()
        raise URLValidationError("DNS resolution failed.") from exc

    future.add_done_callback(lambda _f: _dns_semaphore.release())
    try:
        return future.result(timeout=timeout_seconds)
    except FuturesTimeoutError as exc:
        raise URLValidationError("DNS resolution timed out.") from exc
    except OSError as exc:
        raise URLValidationError("DNS resolution failed.") from exc


def validate_outbound_url(
    url: str,
    *,
    allow_http: bool = False,
    allowed_ports: Optional[set[int]] = None,
    allow_redirects: bool = False,
    resolver: Optional[ResolverFn] = None,
    dns_timeout_seconds: float = 2.0,
) -> URLValidationResult:
    """Validate an outbound URL against SSRF, scheme, port, and DNS policies."""
    if not isinstance(url, str) or not url.strip():
        raise URLValidationError("Outbound URL must be a non-empty string.")

    cleaned = url.strip()
    try:
        parsed = urlparse(cleaned)
    except ValueError as exc:
        raise URLValidationError("Outbound URL is malformed.") from exc

    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    scheme = (parsed.scheme or "").lower()
    if scheme not in allowed_schemes:
        raise URLValidationError(f"Unsupported URL scheme '{scheme or 'none'}'.")

    if parsed.username is not None or parsed.password is not None:
        raise URLValidationError("Outbound URL must not contain embedded credentials.")

    if parsed.fragment:
        raise URLValidationError("Outbound URL must not contain fragments.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or not hostname.isascii() or any(ch.isspace() for ch in hostname):
        raise URLValidationError("Outbound URL must include a valid ASCII hostname.")

    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise URLValidationError("Outbound URL contains an invalid port.") from exc

    port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
    if not (1 <= port <= 65535):
        raise URLValidationError("Outbound URL port is out of range.")

    permitted_ports = allowed_ports if allowed_ports is not None else ({443, 80} if allow_http else {443})
    if port not in permitted_ports:
        raise URLValidationError(f"Outbound URL port {port} is not permitted.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False

    if is_ip_literal:
        if not _is_public_ip(hostname):
            raise URLValidationError("Outbound IP address is not a public routable address.")
        resolved = (hostname,)
    else:
        if resolver is not None:
            try:
                raw_ips = list(dict.fromkeys(resolver(hostname, port)))
            except URLValidationError:
                raise
            except TimeoutError as exc:
                raise URLValidationError("DNS resolution timed out.") from exc
            except Exception as exc:
                raise URLValidationError("DNS resolution failed.") from exc
        else:
            raw_ips = _default_resolve(hostname, port, dns_timeout_seconds)

        if not raw_ips:
            raise URLValidationError("DNS resolution returned no addresses.")

        for ip_str in raw_ips:
            if not _is_public_ip(ip_str):
                raise URLValidationError(
                    f"Hostname '{hostname}' resolved to a prohibited non-public address."
                )
        resolved = tuple(raw_ips)

    return URLValidationResult(
        normalized_url=cleaned,
        scheme=scheme,
        hostname=hostname,
        port=port,
        resolved_addresses=resolved,
        follow_redirects=allow_redirects,
    )
