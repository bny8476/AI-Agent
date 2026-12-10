import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.app.llm.base import ChatMessage, LLMProviderUnavailableError
from backend.app.llm.local import LocalLLMProvider


def _mock_client(response_content: str):
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {
        "model": "hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M",
        "message": {"content": response_content},
    }
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.post = AsyncMock(return_value=mock_resp)
    return client


def test_qwen3_think_false_appends_no_think_without_mutating_input() -> None:
    provider = LocalLLMProvider(
        base_url="http://localhost:11434",
        model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M",
        max_tokens=512,
        think=False,
    )
    msgs = [ChatMessage(role="system", content="sys"), ChatMessage(role="user", content="Explain RAG")]
    client = _mock_client("RAG retrieves context.")

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=client):
        resp = asyncio.run(provider.chat(msgs))

    assert resp.content == "RAG retrieves context."
    assert msgs[1].content == "Explain RAG"
    payload = client.post.call_args.kwargs["json"]
    assert payload["think"] is False
    assert payload["options"]["num_predict"] == 512
    assert payload["messages"][0]["content"] == "sys"
    assert payload["messages"][1]["content"].endswith("/no_think")


def test_qwen3_does_not_duplicate_no_think_suffix() -> None:
    provider = LocalLLMProvider(model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M", think=False)
    msgs = [ChatMessage(role="user", content="Explain RAG\n/no_think")]
    client = _mock_client("ok")

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=client):
        asyncio.run(provider.chat(msgs))

    sent = client.post.call_args.kwargs["json"]["messages"][0]["content"]
    assert sent.count("/no_think") == 1


def test_non_qwen3_and_think_true_are_unchanged() -> None:
    for model, think in [("llama3.2:latest", False), ("hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M", True)]:
        provider = LocalLLMProvider(model=model, think=think)
        msgs = [ChatMessage(role="user", content="Explain RAG")]
        client = _mock_client("ok")
        with patch("backend.app.llm.local.httpx.AsyncClient", return_value=client):
            asyncio.run(provider.chat(msgs))
        sent = client.post.call_args.kwargs["json"]["messages"][0]["content"]
        assert sent == "Explain RAG"


def test_empty_post_think_response_raises_generation_error() -> None:
    provider = LocalLLMProvider(model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M", think=False)
    msgs = [ChatMessage(role="user", content="Explain RAG")]
    client = _mock_client("   ")

    with patch("backend.app.llm.local.httpx.AsyncClient", return_value=client):
        with pytest.raises(LLMProviderUnavailableError):
            asyncio.run(provider.chat(msgs))
