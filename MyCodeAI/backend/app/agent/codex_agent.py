from typing import List, Optional

from backend.app.config.settings import Settings
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.models.chat import ChatMessageSchema


class CodexAgent:
    """Specialized software engineering AI agent (Codex mode)."""

    def __init__(self, settings: Settings, llm: LLMProvider) -> None:
        self._settings = settings
        self._llm = llm

    def _system_prompt(self) -> str:
        prompt_path = self._settings.prompts_dir / "system" / "coding_assistant.txt"
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8").strip()
        return "You are MyAI Codex, a specialized software engineering assistant."

    async def run(
        self,
        message: str,
        history: List[ChatMessageSchema],
        project_id: Optional[str] = None,
    ) -> LLMResponse:
        messages: List[ChatMessage] = [ChatMessage(role="system", content=self._system_prompt())]
        for item in history:
            messages.append(ChatMessage(role=item.role, content=item.content))
        messages.append(ChatMessage(role="user", content=message))
        return await self._llm.chat(messages)
