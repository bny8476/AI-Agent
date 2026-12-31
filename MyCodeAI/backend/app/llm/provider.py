from typing import Optional

import httpx

from backend.app.config.settings import Settings
from backend.app.llm.base import LLMConfigurationError, LLMProvider
from backend.app.llm.custom import CustomTinyGPTProvider
from backend.app.llm.local import LocalLLMProvider, MockLLMProvider


def create_llm_provider(
    settings: Settings,
    http_client: Optional[httpx.AsyncClient] = None,
) -> LLMProvider:
    """Factory that instantiates the configured LLMProvider."""
    provider = settings.llm_provider.lower().strip()

    if provider == "mock":
        return MockLLMProvider(model=settings.llm_model)

    if provider == "ollama":
        return LocalLLMProvider(
            model=settings.llm_model,
            base_url=settings.llm_base_url or "http://localhost:11434",
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            timeout_seconds=settings.llm_timeout_seconds,
            think=settings.llm_ollama_think,
            keep_alive=settings.llm_ollama_keep_alive,
            http_client=http_client,
        )

    if provider == "custom":
        return CustomTinyGPTProvider(model=settings.llm_model or "tiny_gpt")

    if provider in {"openai", "anthropic", "gemini"}:
        raise LLMConfigurationError(
            f"Cloud LLM_PROVIDER '{settings.llm_provider}' is not supported. "
            "Only local 'ollama' (or 'mock'/'custom' for testing) is supported."
        )

    raise LLMConfigurationError(f"Unknown LLM_PROVIDER: '{settings.llm_provider}'")
