"""Unit tests for pinned-IP safe_fetch SSRF transport."""

from __future__ import annotations

import asyncio
import ssl

import httpx
import pytest

from backend.app.security.safe_fetch import SafeFetchError, safe_fetch

trustme = pytest.importorskip("trustme")


class _RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self, status_code: int = 200, chunks: list[bytes] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.status_code = status_code
        self.chunks = chunks if chunks is not None else [b"ok"]

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)

        async def _stream():
            for c in self.chunks:
                yield c

        return httpx.Response(self.status_code, content=_stream())


@pytest.mark.asyncio
async def test_safe_fetch_pins_ip_preserves_host_and_sni() -> None:
    transport = _RecordingTransport(chunks=[b"hello"])
    res = await safe_fetch(
        "https://example.com/api?x=1",
        resolver=lambda _h, _p: ["93.184.216.34"],
        transport=transport,
    )
    assert res.status_code == 200
    assert res.body == b"hello"
    assert res.pinned_ip == "93.184.216.34"
    assert len(transport.requests) == 1
    req = transport.requests[0]
    assert req.url.host == "93.184.216.34"
    assert req.headers["Host"] == "example.com"
    assert req.extensions.get("sni_hostname") == "example.com"


@pytest.mark.asyncio
async def test_safe_fetch_ipv6_and_non_default_port() -> None:
    transport = _RecordingTransport()
    res = await safe_fetch(
        "https://example.com:8443/v1",
        allowed_ports={8443},
        resolver=lambda _h, _p: ["2606:2800:220:1:248:1893:25c8:1946"],
        transport=transport,
    )
    assert res.pinned_ip == "2606:2800:220:1:248:1893:25c8:1946"
    req = transport.requests[0]
    assert req.url.host == "2606:2800:220:1:248:1893:25c8:1946"
    assert req.url.port == 8443
    assert req.headers["Host"] == "example.com:8443"
    assert req.extensions.get("sni_hostname") == "example.com"


@pytest.mark.asyncio
async def test_safe_fetch_rejects_redirects_oversize_methods_and_headers() -> None:
    redir_transport = _RecordingTransport(status_code=302)
    with pytest.raises(SafeFetchError, match="Redirects are disabled"):
        await safe_fetch(
            "https://example.com/",
            resolver=lambda _h, _p: ["93.184.216.34"],
            transport=redir_transport,
        )

    big_transport = _RecordingTransport(chunks=[b"a" * 60, b"b" * 60])
    with pytest.raises(SafeFetchError, match="exceeded maximum allowed size"):
        await safe_fetch(
            "https://example.com/",
            max_response_bytes=100,
            resolver=lambda _h, _p: ["93.184.216.34"],
            transport=big_transport,
        )

    with pytest.raises(SafeFetchError, match="Unsupported HTTP method"):
        await safe_fetch("https://example.com/", method="POST")

    with pytest.raises(SafeFetchError, match="Caller-controlled header"):
        await safe_fetch("https://example.com/", headers={"Host": "evil.com"})

    with pytest.raises(SafeFetchError, match="not a public routable address"):
        await safe_fetch("https://127.0.0.1/")


@pytest.mark.asyncio
async def test_safe_fetch_local_tls_sni_and_hostname_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "backend.app.security.url_validator._is_public_ip",
        lambda ip: ip == "127.0.0.1",
    )
    ca = trustme.CA()
    good_cert = ca.issue_cert("test-good.example")
    other_cert = ca.issue_cert("test-other.example")

    client_ctx = ssl.create_default_context()
    ca.configure_trust(client_ctx)

    async def _run_against_cert(leaf_cert: trustme.LeafCert) -> tuple[str | None, str | None, str]:
        observed_sni: str | None = None
        observed_host: str | None = None
        observed_peer: str = ""

        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        leaf_cert.configure_cert(server_ctx)

        def _sni_cb(_sock: ssl.SSLSocket, server_name: str | None, _ctx: ssl.SSLContext) -> None:
            nonlocal observed_sni
            observed_sni = server_name

        server_ctx.sni_callback = _sni_cb

        async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal observed_host, observed_peer
            try:
                sockname = writer.get_extra_info("sockname")
                if sockname:
                    observed_peer = str(sockname[0])
                raw = await reader.readuntil(b"\r\n\r\n")
                for line in raw.decode("ascii", errors="ignore").split("\r\n"):
                    if line.lower().startswith("host:"):
                        observed_host = line.split(":", 1)[1].strip()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
                )
                await writer.drain()
            finally:
                writer.close()

        server = await asyncio.start_server(_handle, "127.0.0.1", 0, ssl=server_ctx)
        port = server.sockets[0].getsockname()[1]
        try:
            transport = httpx.AsyncHTTPTransport(verify=client_ctx)
            res = await safe_fetch(
                f"https://test-good.example:{port}/",
                allowed_ports={port},
                resolver=lambda _h, _p: ["127.0.0.1"],
                transport=transport,
            )
            assert res.status_code == 200
            assert res.body == b"ok"
            assert res.pinned_ip == "127.0.0.1"
            return observed_sni, observed_host, observed_peer
        finally:
            server.close()
            await server.wait_closed()

    sni, host, peer = await _run_against_cert(good_cert)
    assert sni == "test-good.example"
    assert host is not None and host.startswith("test-good.example:")
    assert peer == "127.0.0.1"

    with pytest.raises(SafeFetchError, match="Outbound HTTP request failed"):
        await _run_against_cert(other_cert)
