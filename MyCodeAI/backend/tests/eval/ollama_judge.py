"""Custom DeepEval judge backed by local Ollama (LocalLLMProvider)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from backend.app.llm.base import ChatMessage
from backend.app.llm.local import LocalLLMProvider

try:
    from deepeval.models import DeepEvalBaseLLM
except ImportError:  # pragma: no cover - allows unit testing adapter without deepeval installed
    class DeepEvalBaseLLM:  # type: ignore[no-redef]
        def __init__(self, model: Optional[str] = None, *args: Any, **kwargs: Any) -> None:
            self.model_name = model


T = TypeVar("T", bound=BaseModel)


_JSON_FENCE_RE = re.compile(r"^```(?:json)?\r?\n(.*)\r?\n```$", re.DOTALL | re.IGNORECASE)


def _normalize_json_response(text: str) -> str:
    """Strip one outer ``` or ```json fence; reject prose or unclosed fences."""
    stripped = text.strip()
    if stripped.startswith("```"):
        match = _JSON_FENCE_RE.fullmatch(stripped)
        if not match:
            return stripped
        return match.group(1).strip()
    return stripped


class OllamaJudgeError(RuntimeError):
    """Raised when the local Ollama judge fails or returns invalid structured output."""


class OllamaDeepEvalJudge(DeepEvalBaseLLM):
    """Sequential, local-only DeepEval judge using LocalLLMProvider."""

    def __init__(
        self,
        *,
        provider: Optional[LocalLLMProvider] = None,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3:0.6b",
        max_tokens: int = 512,
    ) -> None:
        self._model_name = model
        self._max_tokens = max_tokens
        self._provider = provider or LocalLLMProvider(
            base_url=base_url,
            model=model,
        )
        self._lock = asyncio.Lock()
        super().__init__(model=model)

    def load_model(self) -> LocalLLMProvider:
        return self._provider

    def get_model_name(self) -> str:
        return f"ollama/{self._model_name}"

    async def a_generate(self, prompt: str, schema: Optional[Type[T]] = None) -> str | T:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be a non-empty string.")

        async with self._lock:
            messages = [ChatMessage(role="user", content=prompt)]
            kwargs: dict[str, Any] = {
                "temperature": 0.0,
                "max_tokens": self._max_tokens,
                "think": False,
            }
            if schema is not None:
                kwargs["format"] = "json"

            try:
                response = await self._provider.chat(messages, **kwargs)
            except Exception as exc:
                raise OllamaJudgeError("Local Ollama judge request failed.") from exc

            content = (response.content or "").strip()
            if schema is None:
                return content

            try:
                parsed = json.loads(_normalize_json_response(content))
            except json.JSONDecodeError as exc:
                raise OllamaJudgeError("Ollama judge returned malformed JSON.") from exc

            try:
                return schema.model_validate(parsed)
            except ValidationError as exc:
                raise OllamaJudgeError("Ollama judge JSON failed schema validation.") from exc

    def generate(self, prompt: str, schema: Optional[Type[T]] = None) -> str | T:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.a_generate(prompt, schema=schema))
        raise OllamaJudgeError("Use a_generate() when an asyncio event loop is already running.")
