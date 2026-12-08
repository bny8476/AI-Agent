import re
from typing import Any, List

import httpx

from backend.app.llm.base import (
    ChatMessage,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMResponse,
    LLMTimeoutError,
)


def _extract_final_answer(content: str) -> str:
    """Safely separate Qwen3 thinking blocks from the final user-facing answer."""
    if "<think>" in content and "</think>" in content:
        cleaned = re.sub(r"<think>.*?</think>\s*", "", content, flags=re.DOTALL).strip()
        if cleaned:
            return cleaned
    if "</think>" in content:
        after = content.rsplit("</think>", 1)[-1].strip()
        if after:
            return after
    return content.strip()


class LocalLLMProvider(LLMProvider):
    """Local LLM provider for Ollama."""

    def __init__(
        self,
        model: str = "llama3.1",
        base_url: str = "http://localhost:11434",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout_seconds: int = 60,
        think: bool = False,
    ) -> None:
        self._model = model
        self._base_url = (base_url or "http://localhost:11434").rstrip("/")
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout_seconds
        self._think = think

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
            "think": kwargs.get("think", self._think),
            "options": {
                "temperature": kwargs.get("temperature", self._temperature),
                "num_predict": kwargs.get("max_tokens", self._max_tokens),
            },
        }
        timeout = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError("Request to local Ollama server timed out.") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderUnavailableError(
                "Failed to communicate with local Ollama server."
            ) from exc

        usage = {}
        if "prompt_eval_count" in data:
            usage["prompt_tokens"] = data["prompt_eval_count"]
        if "eval_count" in data:
            usage["completion_tokens"] = data["eval_count"]

        return LLMResponse(
            content=_extract_final_answer(data["message"]["content"]),
            model=data.get("model", self._model),
            provider=self.provider_name,
            usage=usage,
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
