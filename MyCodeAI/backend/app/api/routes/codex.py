import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.agent.codex_agent import CodexAgent
from backend.app.api.dependencies import get_llm_provider
from backend.app.config.settings import Settings, get_settings
from backend.app.llm.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.models.chat import ChatRequest, ChatResponse

logger = logging.getLogger("mycodeai.codex")
router = APIRouter(prefix="/api", tags=["codex"])


@router.post("/codex", response_model=ChatResponse)
async def codex(
    request: ChatRequest,
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
) -> ChatResponse:
    request_id = str(uuid.uuid4())
    agent = CodexAgent(settings=settings, llm=llm)

    logger.info(
        "codex_request request_id=%s provider=%s project_id=%s history_len=%d",
        request_id,
        llm.provider_name,
        request.project_id,
        len(request.history),
    )

    try:
        result = await agent.run(
            request.message,
            request.history,
            project_id=request.project_id,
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
    )
