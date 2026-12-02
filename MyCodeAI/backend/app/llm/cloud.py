from typing import Any, Dict, List

import httpx

from backend.app.llm.base import (
    ChatMessage,
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMResponse,
    LLMTimeoutError,
)


class CloudLLMProvider(LLMProvider):
    """Cloud LLM provider supporting OpenAI-compatible, Anthropic, and Gemini APIs."""

    def __init__(
        self,
        provider: str,
        model: str,
        api_key: str,
        base_url: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout_seconds: int = 60,
    ) -> None:
        self._provider = provider.lower().strip()
        self._model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout_seconds

        if not self._api_key:
            raise LLMConfigurationError(
                f"LLM_API_KEY is required for cloud provider '{self._provider}'."
            )

    @property
    def provider_name(self) -> str:
        return self._provider

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        return await self.chat([ChatMessage(role="user", content=prompt)], **kwargs)

    async def chat(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        if self._provider == "openai":
            return await self._chat_openai(messages, **kwargs)
        if self._provider == "anthropic":
            return await self._chat_anthropic(messages, **kwargs)
        if self._provider == "gemini":
            return await self._chat_gemini(messages, **kwargs)
        raise LLMConfigurationError(f"Unsupported cloud provider: {self._provider}")

    async def _post_json(self, url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Request to {self._provider} timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            raise LLMProviderUnavailableError(
                f"{self._provider} returned HTTP {status}."
            ) from exc
        except httpx.RequestError as exc:
            raise LLMProviderUnavailableError(
                f"Failed to connect to {self._provider}."
            ) from exc

    async def _chat_openai(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        base_url = self._base_url or "https://api.openai.com/v1"
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": kwargs.get("model", self._model),
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": kwargs.get("temperature", self._temperature),
            "max_tokens": kwargs.get("max_tokens", self._max_tokens),
        }
        data = await self._post_json(url, headers, payload)
        content = data["choices"][0]["message"]["content"]
        return LLMResponse(
            content=content,
            model=data.get("model", self._model),
            provider=self._provider,
            usage=data.get("usage", {}),
        )

    async def _chat_anthropic(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        base_url = self._base_url or "https://api.anthropic.com/v1"
        url = f"{base_url}/messages"
        system_parts = [m.content for m in messages if m.role == "system"]
        chat_messages = [
            {"role": m.role, "content": m.content}
            for m in messages
            if m.role != "system"
        ]
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: Dict[str, Any] = {
            "model": kwargs.get("model", self._model),
            "messages": chat_messages,
            "max_tokens": kwargs.get("max_tokens", self._max_tokens),
            "temperature": kwargs.get("temperature", self._temperature),
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        data = await self._post_json(url, headers, payload)
        content = data["content"][0]["text"]
        return LLMResponse(
            content=content,
            model=data.get("model", self._model),
            provider=self._provider,
            usage=data.get("usage", {}),
        )

    async def _chat_gemini(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        model = kwargs.get("model", self._model)
        base_url = self._base_url or "https://generativelanguage.googleapis.com/v1beta"
        url = f"{base_url}/models/{model}:generateContent?key={self._api_key}"
        system_parts = [m.content for m in messages if m.role == "system"]
        contents = [
            {
                "role": "model" if m.role == "assistant" else "user",
                "parts": [{"text": m.content}],
            }
            for m in messages
            if m.role != "system"
        ]
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": kwargs.get("temperature", self._temperature),
                "maxOutputTokens": kwargs.get("max_tokens", self._max_tokens),
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        data = await self._post_json(url, {"Content-Type": "application/json"}, payload)
        content = data["candidates"][0]["content"]["parts"][0]["text"]
        return LLMResponse(
            content=content,
            model=model,
            provider=self._provider,
            usage=data.get("usageMetadata", {}),
        )
