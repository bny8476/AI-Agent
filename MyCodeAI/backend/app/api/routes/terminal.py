import subprocess
import sys
from datetime import datetime
from functools import lru_cache
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from backend.app.auth.dependencies import get_current_user
from backend.app.config.settings import get_settings
from backend.app.database.models import User
from backend.app.projects.manager import ProjectNotFoundError
from backend.app.security.guardrails import GuardrailsEngine
from backend.app.terminal.approval_manager import (
    CommandApprovalError,
    CommandApprovalManager,
    CommandApprovalRecord,
)
from backend.app.terminal.session_manager import (
    TerminalLimitError,
    TerminalNotFoundError,
    TerminalSecurityError,
    TerminalSessionManager,
)

_guardrails = GuardrailsEngine()


def _sanitize_terminal_payload(payload: Any) -> Any:
    try:
        return _guardrails.sanitize_output(payload).sanitized_output
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Terminal output sanitization failed.",
        ) from exc


def _require_terminal_enabled() -> None:
    if not get_settings().effective_enable_terminal:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Terminal routes are disabled in this deployment mode.",
        )


router = APIRouter(
    prefix="/api/terminal",
    tags=["terminal"],
    dependencies=[Depends(_require_terminal_enabled)],
)


@lru_cache
def get_terminal_manager() -> TerminalSessionManager:
    s = get_settings()
    return TerminalSessionManager(
        max_sessions_per_user=s.terminal_max_sessions_per_user,
        max_output_chars=s.terminal_max_output_chars,
        max_command_length=s.terminal_max_command_length,
        default_timeout_seconds=s.terminal_default_timeout_seconds,
        session_ttl_seconds=s.terminal_session_ttl_seconds,
    )


class TerminalSessionCreate(BaseModel):
    project_id: Optional[str] = None
    workspace_token: Optional[str] = None


class PickFolderResponse(BaseModel):
    cancelled: bool
    workspace_token: Optional[str] = None
    name: Optional[str] = None


class OpenExplorerRequest(BaseModel):
    workspace_token: str


class TerminalRunRequest(BaseModel):
    command: str


class TerminalSessionOut(BaseModel):
    session_id: str
    project_id: str
    status: str
    command: List[str]
    exit_code: Optional[int] = None
    created_at: datetime
    updated_at: datetime


@router.post("/pick-folder", response_model=PickFolderResponse)
def pick_workspace_folder(
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> PickFolderResponse:
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import tkinter as tk, tkinter.filedialog as fd; "
                    "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
                    "print(fd.askdirectory(title='Open Folder') or ''); root.destroy()"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Native folder picker is unavailable in this environment.",
        ) from exc

    selected = (proc.stdout or "").strip()
    if not selected:
        return PickFolderResponse(cancelled=True)
    try:
        token, name = manager.register_workspace(current_user.user_id, selected)
        return PickFolderResponse(cancelled=False, workspace_token=token, name=name)
    except TerminalSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/workspace-status/{workspace_token}")
def get_workspace_status(
    workspace_token: str,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> dict:
    from pathlib import Path

    try:
        folder = manager.resolve_workspace(current_user.user_id, workspace_token)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"valid": True, "name": Path(folder).name or "Workspace"}


@router.post("/open-explorer")
def open_workspace_in_explorer(
    payload: OpenExplorerRequest,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> dict[str, bool]:
    try:
        folder_path = manager.resolve_workspace(current_user.user_id, payload.workspace_token)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        subprocess.Popen(["explorer.exe", folder_path])
        return {"opened": True}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to open Windows Explorer.",
        ) from exc


@router.post("/sessions", response_model=TerminalSessionOut, status_code=status.HTTP_201_CREATED)
def create_terminal_session(
    payload: TerminalSessionCreate,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> TerminalSessionOut:
    try:
        s = manager.create_session(
            owner_id=current_user.user_id,
            project_id=payload.project_id,
            workspace_token=payload.workspace_token,
        )
        return TerminalSessionOut(
            session_id=s.session_id,
            project_id=s.project_id,
            status=s.status,
            command=s.command,
            exit_code=s.exit_code,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TerminalLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.get("/sessions", response_model=List[TerminalSessionOut])
def list_terminal_sessions(
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> List[TerminalSessionOut]:
    return [
        TerminalSessionOut(
            session_id=s.session_id,
            project_id=s.project_id,
            status=s.status,
            command=s.command,
            exit_code=s.exit_code,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
        for s in manager.list_sessions(owner_id=current_user.user_id)
    ]


@router.post("/sessions/{session_id}/run", response_model=TerminalSessionOut)
def run_terminal_command(
    session_id: str,
    payload: TerminalRunRequest,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> TerminalSessionOut:
    try:
        s = manager.run_command(session_id, owner_id=current_user.user_id, command_str=payload.command)
        return TerminalSessionOut(
            session_id=s.session_id,
            project_id=s.project_id,
            status=s.status,
            command=s.command,
            exit_code=s.exit_code,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TerminalSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TerminalLimitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/output")
def get_terminal_output(
    session_id: str,
    stdout_offset: int = Query(default=0, ge=0),
    stderr_offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> dict:
    try:
        raw_output = manager.get_output(
            session_id,
            owner_id=current_user.user_id,
            stdout_offset=stdout_offset,
            stderr_offset=stderr_offset,
        )
        return _sanitize_terminal_payload(raw_output)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/stop", response_model=TerminalSessionOut)
def stop_terminal_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> TerminalSessionOut:
    try:
        s = manager.stop_session(session_id, owner_id=current_user.user_id)
        return TerminalSessionOut(
            session_id=s.session_id,
            project_id=s.project_id,
            status=s.status,
            command=s.command,
            exit_code=s.exit_code,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_terminal_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
) -> None:
    try:
        manager.close_session(session_id, owner_id=current_user.user_id)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@lru_cache
def get_command_approval_manager() -> CommandApprovalManager:
    return CommandApprovalManager()


class CommandApprovalCreateRequest(BaseModel):
    workspace_token: str
    command: str


class CommandApprovalExecuteRequest(BaseModel):
    workspace_token: str
    command: str
    session_id: Optional[str] = None


class CommandApprovalOut(BaseModel):
    approval_id: str
    workspace_token: str
    working_directory: str
    command: str
    category: str
    npm_packages: List[str]
    status: str
    session_id: Optional[str] = None
    exit_code: Optional[int] = None
    output: str = ""
    error: Optional[str] = None


def _approval_to_out(rec: CommandApprovalRecord) -> CommandApprovalOut:
    return CommandApprovalOut(
        approval_id=rec.approval_id,
        workspace_token=rec.workspace_token,
        working_directory=rec.working_directory,
        command=rec.command,
        category=rec.category,
        npm_packages=rec.npm_packages,
        status=rec.status,
        session_id=rec.session_id,
        exit_code=rec.exit_code,
        output=_sanitize_terminal_payload(rec.output),
        error=_sanitize_terminal_payload(rec.error) if rec.error is not None else None,
    )


@router.post("/approvals", response_model=CommandApprovalOut, status_code=status.HTTP_201_CREATED)
def create_command_approval(
    payload: CommandApprovalCreateRequest,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
    approval_manager: CommandApprovalManager = Depends(get_command_approval_manager),
) -> CommandApprovalOut:
    try:
        workspace_root = manager.resolve_workspace(current_user.user_id, payload.workspace_token)
        rec = approval_manager.create_approval(
            owner_id=current_user.user_id,
            workspace_token=payload.workspace_token,
            workspace_root=workspace_root,
            command=payload.command,
            working_directory=workspace_root,
            validate_fn=manager._validate_command,
        )
        return _approval_to_out(rec)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (TerminalSecurityError, CommandApprovalError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/approvals/{approval_id}/approve", response_model=CommandApprovalOut)
def approve_command(
    approval_id: str,
    current_user: User = Depends(get_current_user),
    approval_manager: CommandApprovalManager = Depends(get_command_approval_manager),
) -> CommandApprovalOut:
    try:
        rec = approval_manager.approve(approval_id, current_user.user_id)
        return _approval_to_out(rec)
    except CommandApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/approvals/{approval_id}/reject", response_model=CommandApprovalOut)
def reject_command(
    approval_id: str,
    current_user: User = Depends(get_current_user),
    approval_manager: CommandApprovalManager = Depends(get_command_approval_manager),
) -> CommandApprovalOut:
    try:
        rec = approval_manager.reject(approval_id, current_user.user_id)
        return _approval_to_out(rec)
    except CommandApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/approvals/{approval_id}/execute", response_model=CommandApprovalOut)
def execute_approved_command(
    approval_id: str,
    payload: CommandApprovalExecuteRequest,
    current_user: User = Depends(get_current_user),
    manager: TerminalSessionManager = Depends(get_terminal_manager),
    approval_manager: CommandApprovalManager = Depends(get_command_approval_manager),
) -> CommandApprovalOut:
    try:
        workspace_root = manager.resolve_workspace(current_user.user_id, payload.workspace_token)
        rec = approval_manager.consume_for_execution(
            approval_id=approval_id,
            owner_id=current_user.user_id,
            workspace_root=workspace_root,
            command=payload.command,
            working_directory=workspace_root,
        )
        session_id = payload.session_id
        if not session_id:
            sess = manager.create_session(
                owner_id=current_user.user_id,
                workspace_path=workspace_root,
            )
            session_id = sess.session_id
        sess = manager.run_command(
            session_id=session_id,
            owner_id=current_user.user_id,
            command_str=rec.command,
        )
        rec.session_id = sess.session_id
        rec.exit_code = sess.exit_code
        return _approval_to_out(rec)
    except TerminalNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (TerminalSecurityError, TerminalLimitError, CommandApprovalError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
