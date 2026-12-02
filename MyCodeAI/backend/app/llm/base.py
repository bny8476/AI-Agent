from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class LLMError(Exception):
    """Base exception for LLM provider errors."""


class LLMConfigurationError(LLMError):
    """Raised when the LLM provider is misconfigured (e.g., missing API key)."""


class LLMProviderUnavailableError(LLMError):
    """Raised when the upstream LLM service is unreachable or returns an error."""


class LLMTimeoutError(LLMError):
    """Raised when an LLM request times out."""


class ChatMessage(BaseModel):
    """Normalized chat message across all LLM providers."""

    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1)


class LLMResponse(BaseModel):
    """Normalized response returned by an LLM provider."""

    content: str
    model: str
    provider: str
    usage: Dict[str, Any] = Field(default_factory=dict)


class LLMProvider(ABC):
    """Abstract interface for all LLM providers (cloud, local, mock)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider identifier."""

    @abstractmethod
    async def generate(self, prompt: str, **kwargs: Any) -> LLMResponse:
        """Generate a completion from a single prompt."""

    @abstractmethod
    async def chat(self, messages: List[ChatMessage], **kwargs: Any) -> LLMResponse:
        """Generate a response from a list of chat messages."""

    async def stream(self, messages: List[ChatMessage], **kwargs: Any) -> AsyncIterator[str]:
        """Stream response chunks. Defaults to yielding the full chat response."""
        response = await self.chat(messages, **kwargs)
        yield response.content

    async def generate_with_tools(
        self,
        messages: List[ChatMessage],
        tools: List[Dict[str, Any]],
        **kwargs: Any,
    ) -> LLMResponse:
        """Generate a response with tool definitions (implemented in later phases)."""
        raise NotImplementedError("Tool calling will be implemented in Phase 5.")
