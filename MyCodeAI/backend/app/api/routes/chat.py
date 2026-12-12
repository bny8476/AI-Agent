import asyncio
import json
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from backend.app.agent.chat_agent import ChatAgent
from backend.app.api.dependencies import (
    get_llm_provider,
    get_project_manager,
    get_rag_retrieval_service,
)
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import Settings, get_settings
from backend.app.database.models import User
from backend.app.harness import AgentHarness, ToolExecutor
from backend.app.llm.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.models.chat import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    WebSearchSourceSchema,
)
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.rag.retrieval import RAGRetrievalService, RetrievalError, RetrievedChunk
from backend.app.services.web_search import WebSearchError, WebSearchService

logger = logging.getLogger("mycodeai.chat")
router = APIRouter(prefix="/api", tags=["chat"])


@router.get("/health", response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        provider=settings.llm_provider,
        model=settings.llm_model,
    )


async def _prepare_chat_context(
    request: ChatRequest,
    current_user: User,
    settings: Settings,
    retrieval: RAGRetrievalService,
    manager: ProjectManager,
    request_id: str,
):
    return await ToolExecutor().execute(
        request=request,
        current_user=current_user,
        settings=settings,
        retrieval=retrieval,
        manager=manager,
        request_id=request_id,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
    retrieval: RAGRetrievalService = Depends(get_rag_retrieval_service),
    manager: ProjectManager = Depends(get_project_manager),
) -> ChatResponse:
    request_id = str(uuid.uuid4())
    harness = AgentHarness()

    logger.info(
        "chat_request request_id=%s provider=%s history_len=%d",
        request_id,
        llm.provider_name,
        len(request.history),
    )

    t_req = time.perf_counter()
    try:
        prepared, result = await harness.run_turn(
            request=request,
            current_user=current_user,
            settings=settings,
            llm=llm,
            retrieval=retrieval,
            manager=manager,
            request_id=request_id,
        )
        logger.info(
            "llm_request_completed request_id=%s total_elapsed=%.2fs",
            request_id,
            time.perf_counter() - t_req,
        )
    except LLMConfigurationError as exc:
        logger.warning("llm_config_error request_id=%s error=%s", request_id, str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except LLMTimeoutError as exc:
        logger.warning("llm_timeout request_id=%s", request_id)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except LLMProviderUnavailableError as exc:
        logger.error("llm_unavailable request_id=%s error=%s", request_id, str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return ChatResponse(
        reply=result.content,
        model=result.model,
        provider=result.provider,
        usage=result.usage,
        request_id=request_id,
        web_search_used=prepared.web_search_used,
        sources=prepared.sources,
        web_search_error=prepared.web_search_error,
        rag_used=prepared.rag_used,
        rag_error=prepared.rag_error,
    )


def _sse_event(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    raw_request: Request,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
    retrieval: RAGRetrievalService = Depends(get_rag_retrieval_service),
    manager: ProjectManager = Depends(get_project_manager),
) -> StreamingResponse:
    request_id = str(uuid.uuid4())
    harness = AgentHarness()
    prepared = await harness.prepare_turn(
        request=request,
        current_user=current_user,
        settings=settings,
        llm=llm,
        retrieval=retrieval,
        manager=manager,
        request_id=request_id,
    )

    async def event_generator():
        yield _sse_event(
            {
                "type": "meta",
                "sources": [s.model_dump() for s in prepared.sources],
                "rag_used": prepared.rag_used,
                "rag_error": prepared.rag_error,
                "web_search_error": prepared.web_search_error,
                "web_search_used": prepared.web_search_used,
                "rag_mode": request.rag_mode,
                "model": settings.llm_model,
            }
        )

        stream_gen = None
        try:
            if hasattr(llm, "chat_stream"):
                stream_gen = llm.chat_stream(prepared.messages)  # type: ignore[attr-defined]
                async for delta in stream_gen:
                    if await raw_request.is_disconnected():
                        return
                    if delta:
                        yield _sse_event({"type": "delta", "content": delta})
                yield _sse_event({"type": "done", "model": settings.llm_model})
            else:
                agent = ChatAgent(settings=settings, llm=llm)
                result = await agent.run(
                    request.message,
                    request.history,
                    retrieved_context=prepared.retrieved_context,
                )
                if result.content:
                    yield _sse_event({"type": "delta", "content": result.content})
                yield _sse_event({"type": "done", "model": result.model})
        except asyncio.CancelledError:
            return
        except (LLMConfigurationError, LLMTimeoutError, LLMProviderUnavailableError) as exc:
            yield _sse_event({"type": "error", "detail": str(exc)})
        finally:
            if stream_gen is not None and hasattr(stream_gen, "aclose"):
                await stream_gen.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
