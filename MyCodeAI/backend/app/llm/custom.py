from pathlib import Path
from typing import List

from backend.app.llm.base import (
    ChatMessage,
    LLMConfigurationError,
    LLMProvider,
    LLMResponse,
)


class CustomTinyGPTProvider(LLMProvider):
    """LLM provider backed by a locally trained TinyGPT checkpoint."""

    provider_name = "custom"

    def __init__(
        self,
        model: str = "tiny_gpt",
        checkpoint_path: str = "training/checkpoints/tiny_gpt.pt",
        tokenizer_path: str = "training/tokenizer/char_tokenizer.json",
    ) -> None:
        self._model_name = model
        self._checkpoint_path = Path(checkpoint_path)
        self._tokenizer_path = Path(tokenizer_path)

    async def chat(self, messages: List[ChatMessage]) -> LLMResponse:
        if not self._checkpoint_path.exists() or not self._tokenizer_path.exists():
            raise LLMConfigurationError(
                f"Custom TinyGPT checkpoint or tokenizer not found at '{self._checkpoint_path}'."
            )
        from training.src.generate import generate_text

        prompt = messages[-1].content if messages else ""
        reply = generate_text(
            prompt=prompt,
            checkpoint_path=str(self._checkpoint_path),
            tokenizer_path=str(self._tokenizer_path),
        )
        return LLMResponse(
            content=reply,
            model=self._model_name,
            provider=self.provider_name,
            usage={"prompt_chars": len(prompt), "completion_chars": len(reply)},
        )

    async def health_check(self) -> bool:
        return self._checkpoint_path.exists() and self._tokenizer_path.exists()
