import logging
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.api.dependencies import get_llm_provider
from backend.app.config.settings import Settings, get_settings
from backend.app.llm.base import (
    ChatMessage,
    LLMConfigurationError,
    LLMProvider,
    LLMProviderUnavailableError,
    LLMTimeoutError,
)
from backend.app.models.chat import ChatRequest, ChatResponse, HealthResponse

logger = logging.getLogger("mycodeai.chat")
router = APIRouter(prefix="/api", tags=["chat"])


def _load_system_prompt(settings: Settings) -> str:
    prompt_path = settings.prompts_dir / "system" / "coding_assistant.txt"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8").strip()
    return "You are MyCodeAI, a helpful AI software engineering assistant."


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
    settings: Settings = Depends(get_settings),
    llm: LLMProvider = Depends(get_llm_provider),
) -> ChatResponse:
    request_id = str(uuid.uuid4())
    system_prompt = _load_system_prompt(settings)

    messages: List[ChatMessage] = [ChatMessage(role="system", content=system_prompt)]
    for item in request.history:
        messages.append(ChatMessage(role=item.role, content=item.content))
    messages.append(ChatMessage(role="user", content=request.message))

    logger.info(
        "chat_request request_id=%s provider=%s history_len=%d",
        request_id,
        llm.provider_name,
        len(request.history),
    )

    try:
        result = await llm.chat(messages)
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
