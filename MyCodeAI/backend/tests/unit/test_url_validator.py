"""Unit tests for SSRF outbound URL validation."""

from __future__ import annotations

import socket
import threading
import time

import pytest

from backend.app.security.url_validator import (
    URLValidationError,
    validate_outbound_url,
)


def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def test_valid_public_https_and_http_urls() -> None:
    res = validate_outbound_url("https://example.com/docs", resolver=_public_resolver)
    assert res.scheme == "https"
    assert res.hostname == "example.com"
    assert res.port == 443
    assert res.resolved_addresses == ("93.184.216.34",)
    assert res.follow_redirects is False

    with pytest.raises(URLValidationError, match="Unsupported URL scheme"):
        validate_outbound_url("http://example.com/docs", resolver=_public_resolver)

    http_res = validate_outbound_url(
        "http://example.com/docs", allow_http=True, resolver=_public_resolver
    )
    assert http_res.scheme == "http"
    assert http_res.port == 80


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "gopher://127.0.0.1:6379/_INFO",
        "https:///missing-host",
        "https://user:secretpass@example.com/path?token=secretq",
        "https://example.com:99999/path",
        "https://example.com:abc/path",
        "https://example.com/path#frag",
        "https://ex\u0430mple.com/path",
        "https://example.com:8443/path",
    ],
)
def test_rejects_malformed_unsupported_credentials_and_ports(bad_url: str) -> None:
    with pytest.raises(URLValidationError) as exc_info:
        validate_outbound_url(bad_url, resolver=_public_resolver)
    msg = str(exc_info.value)
    assert "secretpass" not in msg
    assert "secretq" not in msg


@pytest.mark.parametrize(
    "prohibited_ip",
    [
        "127.0.0.1",
        "[::1]",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "[fe80::1]",
        "[fc00::1]",
        "[::ffff:127.0.0.1]",
        "0.0.0.0",
        "224.0.0.1",
    ],
)
def test_rejects_prohibited_ip_literals(prohibited_ip: str) -> None:
    with pytest.raises(URLValidationError, match="not a public routable address"):
        validate_outbound_url(f"https://{prohibited_ip}/")


def test_dns_resolution_validation_and_failures() -> None:
    res_v6 = validate_outbound_url(
        "https://example.com/", resolver=lambda _h, _p: ["2606:2800:220:1:248:1893:25c8:1946"]
    )
    assert res_v6.resolved_addresses == ("2606:2800:220:1:248:1893:25c8:1946",)

    with pytest.raises(URLValidationError, match="no addresses"):
        validate_outbound_url("https://example.com/", resolver=lambda _h, _p: [])

    with pytest.raises(URLValidationError, match="prohibited non-public address"):
        validate_outbound_url(
            "https://example.com/",
            resolver=lambda _h, _p: ["93.184.216.34", "10.0.0.1"],
        )

    def _timeout_resolver(_h: str, _p: int) -> list[str]:
        raise TimeoutError("timed out")

    with pytest.raises(URLValidationError, match="timed out"):
        validate_outbound_url("https://example.com/", resolver=_timeout_resolver)


def test_default_resolve_timeout_does_not_block_and_releases_on_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def _hung_getaddrinfo(*_args: object, **_kwargs: object) -> list[tuple]:
        started.set()
        release.wait(timeout=5.0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr("backend.app.security.url_validator.socket.getaddrinfo", _hung_getaddrinfo)

    t0 = time.monotonic()
    with pytest.raises(URLValidationError, match="timed out"):
        validate_outbound_url("https://example.com/", dns_timeout_seconds=0.05)
    elapsed = time.monotonic() - t0
    assert started.is_set()
    assert elapsed < 0.5  # Returned without waiting for the 5s hung thread

    release.set()
    # Allow done_callback to release semaphore, then verify capacity is usable
    time.sleep(0.05)
    res = validate_outbound_url("https://example.com/", dns_timeout_seconds=0.5)
    assert res.resolved_addresses == ("93.184.216.34",)


def test_default_resolve_saturation_and_oserror_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.security import url_validator

    monkeypatch.setattr(url_validator, "_DNS_ADMISSION_TIMEOUT_SECONDS", 0.05)
    release = threading.Event()
    entered = 0
    lock = threading.Lock()

    def _blocking_getaddrinfo(*_args: object, **_kwargs: object) -> list[tuple]:
        nonlocal entered
        with lock:
            entered += 1
        release.wait(timeout=5.0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr("backend.app.security.url_validator.socket.getaddrinfo", _blocking_getaddrinfo)

    threads = [
        threading.Thread(
            target=lambda: pytest.raises(
                URLValidationError,
                validate_outbound_url,
                "https://example.com/",
                dns_timeout_seconds=0.05,
            )
        )
        for _ in range(url_validator._DNS_MAX_WORKERS)
    ]
    for t in threads:
        t.start()
    time.sleep(0.1)

    with pytest.raises(URLValidationError, match="capacity exhausted"):
        validate_outbound_url("https://example.com/", dns_timeout_seconds=0.05)

    release.set()
    for t in threads:
        t.join(timeout=2.0)

    def _oserror_getaddrinfo(*_args: object, **_kwargs: object) -> list[tuple]:
        raise OSError("internal-dns-failure")

    monkeypatch.setattr("backend.app.security.url_validator.socket.getaddrinfo", _oserror_getaddrinfo)
    with pytest.raises(URLValidationError, match="DNS resolution failed.") as exc_info:
        validate_outbound_url("https://example.com/", dns_timeout_seconds=0.5)
    assert "internal-dns-failure" not in str(exc_info.value)
