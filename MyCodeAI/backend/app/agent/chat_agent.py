from typing import List, Optional

from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.models.chat import ChatMessageSchema

MAX_CHAT_HISTORY_MESSAGES = 20


class ChatAgent:
    """General-purpose conversational AI agent (ChatGPT mode)."""

    def __init__(self, settings: Settings, llm: LLMProvider) -> None:
        self._settings = settings
        self._llm = llm

    def _system_prompt(self) -> str:
        prompt_path = self._settings.prompts_dir / "system" / "general_assistant.txt"
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8").strip()
        return "You are MyAI, a helpful general-purpose AI assistant."

    def build_messages(
        self,
        message: str,
        history: List[ChatMessageSchema],
        retrieved_context: Optional[str] = None,
    ) -> List[ChatMessage]:
        """Build bounded, ordered chat messages with optional RAG context."""
        messages: List[ChatMessage] = [ChatMessage(role="system", content=self._system_prompt())]
        if retrieved_context:
            messages.append(
                ChatMessage(role="system", content=f"Relevant context:\n{retrieved_context}")
            )

        bounded_history = history[-MAX_CHAT_HISTORY_MESSAGES:]
        for idx, item in enumerate(bounded_history):
            if idx == len(bounded_history) - 1 and item.role == "user" and item.content == message:
                continue
            messages.append(ChatMessage(role=item.role, content=item.content))

        messages.append(ChatMessage(role="user", content=message))
        return messages

    async def run(
        self,
        message: str,
        history: List[ChatMessageSchema],
        retrieved_context: Optional[str] = None,
    ) -> LLMResponse:
        messages = self.build_messages(message, history, retrieved_context=retrieved_context)
        return await self._llm.chat(messages)
