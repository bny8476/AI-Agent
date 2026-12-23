"""Unit tests for Phase 3.3 opt-in LocalLLMProvider raw diagnostics."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from backend.app.llm.base import ChatMessage
from backend.app.llm.local import LLMProviderUnavailableError, LocalLLMProvider


def _make_non_stream_client(payload_data: dict[str, Any]):
    class _FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return payload_data

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any], headers=None, **kwargs) -> _FakeResponse:
            return _FakeResponse()

    return _FakeClient


def _make_stream_client(lines: list[str], *, fail_after: int | None = None):
    class _FakeStreamResp:
        def raise_for_status(self) -> None:
            return None

        async def __aenter__(self) -> "_FakeStreamResp":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def aiter_lines(self):
            for idx, line in enumerate(lines):
                if fail_after is not None and idx >= fail_after:
                    raise httpx.ReadError("simulated stream error")
                yield line

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        def stream(self, method: str, url: str, json: dict[str, Any], headers=None, **kwargs) -> _FakeStreamResp:
            return _FakeStreamResp()

    return _FakeClient


@pytest.mark.asyncio
async def test_diagnostics_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "model": "qwen3:0.6b",
        "message": {"content": "<think>plan</think>Hello!", "thinking": "internal"},
        "done": True,
        "done_reason": "stop",
        "eval_count": 5,
    }
    monkeypatch.setattr(httpx, "AsyncClient", _make_non_stream_client(data))
    provider = LocalLLMProvider(model="qwen3:0.6b")
    resp = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert resp.content == "Hello!"
    assert provider.get_diagnostics() == []


@pytest.mark.asyncio
async def test_non_stream_diagnostics_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "model": "qwen3:0.6b",
        "message": {
            "content": "<think>hidden</think>Hi there!",
            "thinking": "separate thinking field",
        },
        "done": True,
        "done_reason": "length",
        "eval_count": 512,
        "prompt_eval_count": 20,
        "total_duration": 123456,
    }
    monkeypatch.setattr(httpx, "AsyncClient", _make_non_stream_client(data))
    provider = LocalLLMProvider(
        model="qwen3:0.6b", max_tokens=512, diagnostics_enabled=True
    )
    resp = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert resp.content == "Hi there!"

    diags = provider.get_diagnostics()
    assert len(diags) == 1
    d = diags[0]
    assert d["mode"] == "non_stream"
    assert d["raw_content"] == "<think>hidden</think>Hi there!"
    assert d["thinking"] == "separate thinking field"
    assert d["processed_content"] == "Hi there!"
    assert d["done_reason"] == "length"
    assert d["eval_count"] == 512
    assert d["prompt_eval_count"] == 20
    assert d["total_duration"] == 123456
    assert d["reached_max_tokens"] is True


@pytest.mark.asyncio
async def test_stream_diagnostics_ordering_and_bounded_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunks = [
        json.dumps({"message": {"content": "<think>a", "thinking": "t1"}, "done": False}),
        json.dumps({"message": {"content": "</think>Hi ", "thinking": "t2"}, "done": False}),
        json.dumps({"message": {"content": "user!"}, "done": False}),
        json.dumps({"done": True, "done_reason": "stop", "eval_count": 12}),
    ]
    monkeypatch.setattr(httpx, "AsyncClient", _make_stream_client(chunks))
    provider = LocalLLMProvider(
        model="qwen3:0.6b", diagnostics_enabled=True, max_diagnostics=2
    )

    for _ in range(3):
        out = [c async for c in provider.chat_stream([ChatMessage(role="user", content="Hi")])]
        assert "".join(out) == "Hi user!"

    diags = provider.get_diagnostics()
    assert len(diags) == 2
    d = diags[-1]
    assert d["mode"] == "stream"
    assert d["raw_chunks"] == ["<think>a", "</think>Hi ", "user!"]
    assert d["raw_content"] == "<think>a</think>Hi user!"
    assert d["thinking_chunks"] == ["t1", "t2"]
    assert d["processed_content"] == "Hi user!"
    assert d["done_reason"] == "stop"
    assert d["eval_count"] == 12
    assert d["status"] == "completed"


@pytest.mark.asyncio
async def test_stream_diagnostics_error_and_cancellation_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunks = [
        json.dumps({"message": {"content": "partial"}, "done": False}),
        json.dumps({"done": True}),
    ]
    monkeypatch.setattr(httpx, "AsyncClient", _make_stream_client(chunks, fail_after=1))
    provider = LocalLLMProvider(model="qwen3:0.6b", diagnostics_enabled=True)

    with pytest.raises(LLMProviderUnavailableError):
        async for _ in provider.chat_stream([ChatMessage(role="user", content="Hi")]):
            pass

    diags = provider.get_diagnostics()
    assert len(diags) == 1
    assert diags[0]["status"] == "error"
    assert diags[0]["raw_chunks"] == ["partial"]

    provider.clear_diagnostics()
    assert provider.get_diagnostics() == []

    monkeypatch.setattr(httpx, "AsyncClient", _make_stream_client(chunks))
    gen = provider.chat_stream([ChatMessage(role="user", content="Hi")])
    await gen.__anext__()
    await gen.aclose()
    assert provider.get_diagnostics()[0]["status"] == "cancelled"
