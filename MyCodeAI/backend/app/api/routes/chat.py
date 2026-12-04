import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.agent.chat_agent import ChatAgent
from backend.app.api.dependencies import get_llm_provider
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import Settings, get_settings
from backend.app.database.models import User
from backend.app.llm.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.models.chat import ChatRequest, ChatResponse, HealthResponse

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


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
) -> ChatResponse:
    request_id = str(uuid.uuid4())
    agent = ChatAgent(settings=settings, llm=llm)

    logger.info(
        "chat_request request_id=%s provider=%s history_len=%d",
        request_id,
        llm.provider_name,
        len(request.history),
    )

    try:
        result = await agent.run(request.message, request.history)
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
