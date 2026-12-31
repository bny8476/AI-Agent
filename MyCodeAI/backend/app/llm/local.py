import json
import re
from collections import deque
from contextlib import nullcontext
from typing import Any, AsyncIterator, List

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
    if "<think>" in content:
        return content.split("<think>", 1)[0].strip()
    return content.strip()


class _ThinkStreamFilter:
    """Incrementally strips <think>...</think> blocks and stray </think> tags."""

    _OPEN = "<think>"
    _CLOSE = "</think>"

    def __init__(self) -> None:
        self._in_think = False
        self._buf = ""
        self._strip_ws = False

    @staticmethod
    def _trailing_tag_prefix_len(text: str) -> int:
        max_len = 0
        for tag in ("<think>", "</think>"):
            for k in range(1, min(len(tag), len(text)) + 1):
                if text.endswith(tag[:k]) and k > max_len:
                    max_len = k
        return max_len

    def feed(self, delta: str) -> str:
        self._buf += delta
        out: List[str] = []
        while self._buf:
            if self._in_think:
                idx = self._buf.find(self._CLOSE)
                if idx != -1:
                    self._buf = self._buf[idx + len(self._CLOSE) :]
                    self._in_think = False
                    self._strip_ws = True
                    continue
                keep = self._trailing_tag_prefix_len(self._buf)
                self._buf = self._buf[-keep:] if keep else ""
                break

            if self._strip_ws:
                self._buf = self._buf.lstrip()
                if not self._buf:
                    break
                self._strip_ws = False

            i_open = self._buf.find(self._OPEN)
            i_close = self._buf.find(self._CLOSE)
            if i_open != -1 and (i_close == -1 or i_open < i_close):
                if i_open > 0:
                    out.append(self._buf[:i_open])
                self._buf = self._buf[i_open + len(self._OPEN) :]
                self._in_think = True
                continue
            if i_close != -1:
                if i_close > 0:
                    out.append(self._buf[:i_close])
                self._buf = self._buf[i_close + len(self._CLOSE) :]
                self._strip_ws = True
                continue

            keep = self._trailing_tag_prefix_len(self._buf)
            if keep:
                if len(self._buf) > keep:
                    out.append(self._buf[:-keep])
                self._buf = self._buf[-keep:]
            else:
                out.append(self._buf)
                self._buf = ""
            break
        return "".join(out)

    def flush(self) -> str:
        if self._in_think or not self._buf:
            self._buf = ""
            return ""
        out = self._buf.lstrip() if self._strip_ws else self._buf
        self._buf = ""
        return out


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
        keep_alive: str = "10m",
        diagnostics_enabled: bool = False,
        max_diagnostics: int = 20,
        cf_access_client_id: str | None = None,
        cf_access_client_secret: str | None = None,
        gateway_token: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._model = model
        self._base_url = (base_url or "http://localhost:11434").rstrip("/")
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout_seconds
        self._think = think
        self._keep_alive = keep_alive
        self._http_client = http_client
        self._diagnostics_enabled = diagnostics_enabled
        self._diagnostics: deque[dict[str, Any]] = deque(maxlen=max(1, max_diagnostics))
        if cf_access_client_id is None and cf_access_client_secret is None:
            from backend.app.config.settings import get_settings

            settings = get_settings()
            cf_id = settings.cf_access_client_id.strip()
            cf_secret = settings.cf_access_client_secret.strip()
            gw_token = settings.ollama_gateway_token.strip() if gateway_token is None else gateway_token.strip()
        else:
            cf_id = (cf_access_client_id or "").strip()
            cf_secret = (cf_access_client_secret or "").strip()
            if gateway_token is None:
                from backend.app.config.settings import get_settings

                gw_token = get_settings().ollama_gateway_token.strip()
            else:
                gw_token = gateway_token.strip()
        if bool(cf_id) != bool(cf_secret):
            raise ValueError(
                "CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET must both be set or both be empty."
            )
        self._cf_access_headers: dict[str, str] = (
            {
                "CF-Access-Client-Id": cf_id,
                "CF-Access-Client-Secret": cf_secret,
            }
            if cf_id and cf_secret
            else {}
        )
        if gw_token:
            self._cf_access_headers["Authorization"] = f"Bearer {gw_token}"

    def get_diagnostics(self) -> List[dict[str, Any]]:
        """Return bounded in-memory diagnostic records (empty when disabled)."""
        return list(self._diagnostics)

    def clear_diagnostics(self) -> None:
        """Clear in-memory diagnostic records."""
        self._diagnostics.clear()

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        return await self.chat([ChatMessage(role="user", content=prompt)], **kwargs)

    def _build_chat_payload(
        self, messages: List[ChatMessage], *, stream: bool, **kwargs: Any
    ) -> dict[str, Any]:
        model_name = kwargs.get("model", self._model)
        think_enabled = kwargs.get("think", self._think)
        serialized_messages = [{"role": m.role, "content": m.content} for m in messages]
        if "qwen3" in str(model_name).lower() and think_enabled is False:
            for msg in reversed(serialized_messages):
                if msg["role"] == "user":
                    if not msg["content"].rstrip().endswith("/no_think"):
                        msg["content"] = (
                            f"{msg['content'].rstrip()}\n/no_think"
                            if msg["content"].strip()
                            else "/no_think"
                        )
                    break

        return {
            "model": model_name,
            "messages": serialized_messages,
            "stream": stream,
            "think": think_enabled,
            "keep_alive": kwargs.get("keep_alive", self._keep_alive),
            "options": {
                "temperature": kwargs.get("temperature", self._temperature),
                "num_predict": kwargs.get("max_tokens", self._max_tokens),
            },
        }

    async def chat(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        url = f"{self._base_url}/api/chat"
        payload = self._build_chat_payload(messages, stream=False, **kwargs)
        timeout = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)
        try:
            client_cm = (
                nullcontext(self._http_client)
                if self._http_client is not None
                else httpx.AsyncClient(timeout=timeout)
            )
            async with client_cm as client:
                response = await client.post(
                    url,
                    json=payload,
                    headers=self._cf_access_headers or None,
                    timeout=timeout,
                )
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
        for key in ("done", "done_reason", "prompt_eval_duration", "eval_duration", "total_duration"):
            if key in data:
                usage[key] = data[key]

        raw_content = data["message"]["content"]
        final_content = _extract_final_answer(raw_content)
        if self._diagnostics_enabled:
            num_predict = int(payload["options"]["num_predict"])
            eval_count = data.get("eval_count")
            self._diagnostics.append(
                {
                    "mode": "non_stream",
                    "raw_content": raw_content,
                    "thinking": data["message"].get("thinking"),
                    "processed_content": final_content,
                    "done_reason": data.get("done_reason"),
                    "eval_count": eval_count,
                    "prompt_eval_count": data.get("prompt_eval_count"),
                    "total_duration": data.get("total_duration"),
                    "reached_max_tokens": (
                        data.get("done_reason") == "length"
                        or (eval_count is not None and int(eval_count) >= num_predict)
                    ),
                }
            )
        if not final_content.strip():
            raise LLMProviderUnavailableError("Local Ollama model returned no usable final content.")

        return LLMResponse(
            content=final_content,
            model=data.get("model", self._model),
            provider=self.provider_name,
            usage=usage,
        )

    async def chat_stream(
        self, messages: List[ChatMessage], **kwargs: Any
    ) -> AsyncIterator[str]:
        """Stream assistant content deltas incrementally from Ollama /api/chat."""
        url = f"{self._base_url}/api/chat"
        payload = self._build_chat_payload(messages, stream=True, **kwargs)
        timeout = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)
        completed = False
        think_filter = _ThinkStreamFilter()
        raw_chunks: List[str] = []
        thinking_chunks: List[str] = []
        processed_chunks: List[str] = []
        done_reason: Any = None
        eval_count: Any = None
        stream_status = "incomplete"

        try:
            client_cm = (
                nullcontext(self._http_client)
                if self._http_client is not None
                else httpx.AsyncClient(timeout=timeout)
            )
            async with client_cm as client:
                async with client.stream(
                    "POST",
                    url,
                    json=payload,
                    headers=self._cf_access_headers or None,
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        stripped = line.strip()
                        if not stripped:
                            continue
                        try:
                            chunk = json.loads(stripped)
                        except json.JSONDecodeError as exc:
                            raise LLMProviderUnavailableError(
                                "Invalid NDJSON chunk from local Ollama server."
                            ) from exc
                        if not isinstance(chunk, dict):
                            raise LLMProviderUnavailableError(
                                "Unexpected response structure from local Ollama server."
                            )
                        message = chunk.get("message")
                        if isinstance(message, dict):
                            if self._diagnostics_enabled:
                                t_delta = message.get("thinking")
                                if isinstance(t_delta, str) and t_delta:
                                    thinking_chunks.append(t_delta)
                            delta = message.get("content")
                            if isinstance(delta, str) and delta:
                                if self._diagnostics_enabled:
                                    raw_chunks.append(delta)
                                filtered = think_filter.feed(delta)
                                if filtered:
                                    if self._diagnostics_enabled:
                                        processed_chunks.append(filtered)
                                    yield filtered
                        if chunk.get("done") is True:
                            completed = True
                            stream_status = "completed"
                            done_reason = chunk.get("done_reason")
                            eval_count = chunk.get("eval_count")
                            tail = think_filter.flush()
                            if tail:
                                if self._diagnostics_enabled:
                                    processed_chunks.append(tail)
                                yield tail
                            break
        except httpx.TimeoutException as exc:
            stream_status = "error"
            raise LLMTimeoutError("Request to local Ollama server timed out.") from exc
        except httpx.HTTPError as exc:
            stream_status = "error"
            raise LLMProviderUnavailableError(
                "Failed to communicate with local Ollama server."
            ) from exc
        except BaseException:
            stream_status = "cancelled"
            raise
        finally:
            if self._diagnostics_enabled:
                self._diagnostics.append(
                    {
                        "mode": "stream",
                        "raw_chunks": raw_chunks,
                        "raw_content": "".join(raw_chunks),
                        "thinking_chunks": thinking_chunks,
                        "processed_content": "".join(processed_chunks),
                        "done_reason": done_reason,
                        "eval_count": eval_count,
                        "status": stream_status,
                    }
                )

        if not completed:
            raise LLMProviderUnavailableError(
                "Local Ollama stream terminated before completion."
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
            f"and `LLM_BASE_URL` in `.env` to connect a live Ollama model."
        )
        return LLMResponse(
            content=reply,
            model=self._model,
            provider=self.provider_name,
            usage={"prompt_tokens": len(last_user.split()), "completion_tokens": len(reply.split())},
        )
