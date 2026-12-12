from dataclasses import dataclass
from typing import List, Optional, Tuple

from backend.app.agent.chat_agent import ChatAgent
from backend.app.config.settings import Settings
from backend.app.database.models import User
from backend.app.harness.executor import ToolExecutor
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.models.chat import ChatRequest, WebSearchSourceSchema
from backend.app.projects.manager import ProjectManager
from backend.app.rag.retrieval import RAGRetrievalService


@dataclass
class HarnessPreparedTurn:
    """Prepared context, metadata, and messages for a single ChatGPT Mode turn."""

    request_id: str
    messages: List[ChatMessage]
    retrieved_context: Optional[str]
    sources: List[WebSearchSourceSchema]
    web_search_used: bool
    web_search_error: Optional[str]
    rag_used: bool
    rag_error: Optional[str]


class AgentHarness:
    """Lightweight deterministic controller coordinating tools and ChatAgent."""

    def __init__(self, executor: Optional[ToolExecutor] = None) -> None:
        self._executor = executor or ToolExecutor()

    async def prepare_turn(
        self,
        request: ChatRequest,
        current_user: User,
        settings: Settings,
        llm: LLMProvider,
        retrieval: RAGRetrievalService,
        manager: ProjectManager,
        request_id: str,
    ) -> HarnessPreparedTurn:
        (
            retrieved_context,
            sources,
            web_search_used,
            web_search_error,
            rag_used,
            rag_error,
        ) = await self._executor.execute(
            request=request,
            current_user=current_user,
            settings=settings,
            retrieval=retrieval,
            manager=manager,
            request_id=request_id,
        )
        agent = ChatAgent(settings=settings, llm=llm)
        messages = agent.build_messages(
            request.message,
            request.history,
            retrieved_context=retrieved_context,
        )
        return HarnessPreparedTurn(
            request_id=request_id,
            messages=messages,
            retrieved_context=retrieved_context,
            sources=sources,
            web_search_used=web_search_used,
            web_search_error=web_search_error,
            rag_used=rag_used,
            rag_error=rag_error,
        )

    async def run_turn(
        self,
        request: ChatRequest,
        current_user: User,
        settings: Settings,
        llm: LLMProvider,
        retrieval: RAGRetrievalService,
        manager: ProjectManager,
        request_id: str,
    ) -> Tuple[HarnessPreparedTurn, LLMResponse]:
        prepared = await self.prepare_turn(
            request=request,
            current_user=current_user,
            settings=settings,
            llm=llm,
            retrieval=retrieval,
            manager=manager,
            request_id=request_id,
        )
        agent = ChatAgent(settings=settings, llm=llm)
        response = await agent.run(
            request.message,
            request.history,
            retrieved_context=prepared.retrieved_context,
        )
        return prepared, response
