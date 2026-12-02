import pytest

from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMConfigurationError
from backend.app.llm.local import MockLLMProvider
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
