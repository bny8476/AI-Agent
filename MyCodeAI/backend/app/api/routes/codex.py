import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from typing import List, Optional
from pydantic import BaseModel

from backend.app.agent.codex_agent import CodexAgent
from backend.app.api.dependencies import get_llm_provider, get_project_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import Settings, get_settings
from backend.app.database.models import User
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.security.path_validator import PathValidationError
from backend.app.tools.edit.safe_editor import (
    ApplyChangeInput,
    ApplyResult,
    FileChangeInput,
    FileChangeProposal,
    apply_file_changes,
    propose_file_changes,
)
from backend.app.tools.testing.test_runner import (
    TestDiscoveryResult,
    TestRunResult,
    discover_project_tests,
    run_project_tests,
)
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
    current_user: User = Depends(get_current_user),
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
            owner_id=current_user.user_id,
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


class ProposeEditRequest(BaseModel):
    project_id: str
    changes: List[FileChangeInput]


class ApplyEditRequest(BaseModel):
    project_id: str
    changes: List[ApplyChangeInput]


@router.post("/codex/propose-edit", response_model=List[FileChangeProposal])
def propose_edit(
    payload: ProposeEditRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> List[FileChangeProposal]:
    try:
        return propose_file_changes(
            project_id=payload.project_id,
            changes=payload.changes,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


class RunTestsRequest(BaseModel):
    project_id: str
    command: Optional[List[str]] = None


@router.get("/codex/discover-tests/{project_id}", response_model=TestDiscoveryResult)
def discover_tests(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestDiscoveryResult:
    try:
        return discover_project_tests(
            project_id=project_id,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/codex/run-tests", response_model=TestRunResult)
def run_tests(
    payload: RunTestsRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestRunResult:
    try:
        return run_project_tests(
            project_id=payload.project_id,
            owner_id=current_user.user_id,
            command=payload.command,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PathValidationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/codex/apply-edit", response_model=ApplyResult)
def apply_edit(
    payload: ApplyEditRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> ApplyResult:
    try:
        return apply_file_changes(
            project_id=payload.project_id,
            changes=payload.changes,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


class RunTestsRequest(BaseModel):
    project_id: str
    command: Optional[List[str]] = None


@router.get("/codex/discover-tests/{project_id}", response_model=TestDiscoveryResult)
def discover_tests(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestDiscoveryResult:
    try:
        return discover_project_tests(
            project_id=project_id,
            owner_id=current_user.user_id,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/codex/run-tests", response_model=TestRunResult)
def run_tests(
    payload: RunTestsRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> TestRunResult:
    try:
        return run_project_tests(
            project_id=payload.project_id,
            owner_id=current_user.user_id,
            command=payload.command,
            manager=manager,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
