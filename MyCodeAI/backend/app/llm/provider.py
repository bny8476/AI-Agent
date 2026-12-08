from backend.app.config.settings import Settings
from backend.app.llm.base import LLMConfigurationError, LLMProvider
from backend.app.llm.cloud import CloudLLMProvider
from backend.app.llm.custom import CustomTinyGPTProvider
from backend.app.llm.local import LocalLLMProvider, MockLLMProvider


def create_llm_provider(settings: Settings) -> LLMProvider:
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
        )

    if provider == "custom":
        return CustomTinyGPTProvider(model=settings.llm_model or "tiny_gpt")

    if provider in {"openai", "anthropic", "gemini"}:
        return CloudLLMProvider(
            provider=provider,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    raise LLMConfigurationError(f"Unknown LLM_PROVIDER: '{settings.llm_provider}'")
