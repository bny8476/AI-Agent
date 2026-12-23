import httpx
import pytest

from backend.app.config.settings import Settings
from backend.app.llm.base import (
    ChatMessage,
    LLMConfigurationError,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.llm.local import LocalLLMProvider, MockLLMProvider, _extract_final_answer
from backend.app.llm.provider import create_llm_provider


@pytest.mark.asyncio
async def test_mock_llm_provider_chat() -> None:
    provider = MockLLMProvider(model="mock-v1")
    response = await provider.chat([ChatMessage(role="user", content="Explain FastAPI")])
    assert response.provider == "mock"
    assert response.model == "mock-v1"
    assert "Explain FastAPI" in response.content


def test_create_llm_provider_requires_api_key_for_cloud() -> None:
    settings = Settings(llm_provider="openai", llm_api_key="")
    with pytest.raises(LLMConfigurationError):
        create_llm_provider(settings)


def test_create_llm_provider_unknown_provider() -> None:
    settings = Settings(llm_provider="unknown-provider")
    with pytest.raises(LLMConfigurationError):
        create_llm_provider(settings)


@pytest.mark.asyncio
async def test_ollama_provider_success_payload_and_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    class _FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "model": "hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M",
                "message": {
                    "role": "assistant",
                    "content": "Hello from Qwen3!",
                    "thinking": "internal reasoning that must not leak",
                },
                "prompt_eval_count": 12,
                "eval_count": 5,
            }

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url: str, json: dict, headers=None, **kwargs):
            captured["url"] = url
            captured["payload"] = json
            return _FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)

    settings = Settings(
        llm_provider="ollama",
        llm_model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M",
        llm_base_url="http://localhost:11434",
        llm_temperature=0.3,
        llm_max_tokens=1024,
        llm_ollama_think=False,
    )
    provider = create_llm_provider(settings)
    assert isinstance(provider, LocalLLMProvider)

    res = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert captured["url"] == "http://localhost:11434/api/chat"
    assert captured["payload"]["model"] == "hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M"
    assert captured["payload"]["stream"] is False
    assert captured["payload"]["think"] is False
    assert captured["payload"]["options"] == {"temperature": 0.3, "num_predict": 1024}
    assert res.content == "Hello from Qwen3!"
    assert "internal reasoning" not in res.content
    assert res.model == "hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M"
    assert res.provider == "ollama"
    assert res.usage == {"prompt_tokens": 12, "completion_tokens": 5}


@pytest.mark.asyncio
async def test_ollama_provider_missing_usage_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"message": {"role": "assistant", "content": "OK"}}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url: str, json: dict, headers=None, **kwargs):
            return _FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    provider = LocalLLMProvider(model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M")
    res = await provider.chat([ChatMessage(role="user", content="Hi")])
    assert res.content == "OK"
    assert res.usage == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (httpx.ReadTimeout("timed out"), LLMTimeoutError),
        (httpx.ConnectError("connection refused"), LLMProviderUnavailableError),
        (
            httpx.HTTPStatusError(
                "500",
                request=httpx.Request("POST", "http://localhost:11434/api/chat"),
                response=httpx.Response(500),
            ),
            LLMProviderUnavailableError,
        ),
    ],
)
async def test_ollama_provider_error_handling(
    monkeypatch: pytest.MonkeyPatch, exc: Exception, expected: type[Exception]
) -> None:
    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url: str, json: dict, headers=None, **kwargs):
            raise exc

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    provider = LocalLLMProvider(model="hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M")
    with pytest.raises(expected):
        await provider.chat([ChatMessage(role="user", content="Hi")])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<think>internal reasoning</think>\n\nHi there!", "Hi there!"),
        ("Okay, user said Hi.\n</think>\n\nHello! How can I help?", "Hello! How can I help?"),
        ("Paris is the capital of France.", "Paris is the capital of France."),
        ("```python\nprint(1 + 2)\n```", "```python\nprint(1 + 2)\n```"),
    ],
)
def test_extract_final_answer_handles_thinking_and_plain_responses(raw: str, expected: str) -> None:
    assert _extract_final_answer(raw) == expected


def test_general_assistant_prompt_guides_concise_greetings_and_detailed_code() -> None:
    prompt = Settings().prompts_dir / "system" / "general_assistant.txt"
    text = prompt.read_text(encoding="utf-8")
    assert "greetings" in text.lower()
    assert "concise" in text.lower()
    assert "code" in text.lower()
