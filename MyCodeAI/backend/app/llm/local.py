from typing import Any, List

import httpx

from backend.app.llm.base import (
    ChatMessage,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMResponse,
    LLMTimeoutError,
)


class LocalLLMProvider(LLMProvider):
    """Local LLM provider for Ollama."""

    def __init__(
        self,
        model: str = "llama3.1",
        base_url: str = "http://localhost:11434",
        temperature: float = 0.2,
        timeout_seconds: int = 60,
    ) -> None:
        self._model = model
        self._base_url = (base_url or "http://localhost:11434").rstrip("/")
        self._temperature = temperature
        self._timeout = timeout_seconds

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        return await self.chat([ChatMessage(role="user", content=prompt)], **kwargs)

    async def chat(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        url = f"{self._base_url}/api/chat"
        payload = {
            "model": kwargs.get("model", self._model),
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {"temperature": kwargs.get("temperature", self._temperature)},
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError("Request to local Ollama server timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderUnavailableError(
                "Failed to communicate with local Ollama server."
            ) from exc

        return LLMResponse(
            content=data["message"]["content"],
            model=data.get("model", self._model),
            provider=self.provider_name,
            usage={},
        )


class MockLLMProvider(LLMProvider):
    """Deterministic mock LLM provider for offline development and testing."""

    def __init__(self, model: str = "mock-coder-v1") -> None:
        self._model = model

    @property
    def provider_name(self) -> str:
        return "mock"

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        return await self.chat([ChatMessage(role="user", content=prompt)], **kwargs)

    async def chat(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        last_user = next(
            (m.content for m in reversed(messages) if m.role == "user"),
            "",
        )
        reply = (
            f"[MyCodeAI Mock LLM] Received your request:\n\n"
            f"> {last_user}\n\n"
            f"Configure `LLM_PROVIDER` (e.g. `openai`, `anthropic`, `gemini`, `ollama`) "
            f"and `LLM_API_KEY` in `.env` to connect a live model."
        )
        return LLMResponse(
            content=reply,
            model=self._model,
            provider=self.provider_name,
            usage={"prompt_tokens": len(last_user.split()), "completion_tokens": len(reply.split())},
        )
