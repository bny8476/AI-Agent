from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.app.api.dependencies import get_project_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.codebase.languages import get_language_registry
from backend.app.codebase.languages.base import ProjectLanguageReport
from backend.app.models.project import (
    FileContentResponse,
    FileNode,
    ProjectCreate,
    ProjectResponse,
)
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.security.path_validator import PathValidationError

router = APIRouter(
    prefix="/api/projects",
    tags=["projects"],
    dependencies=[Depends(get_current_user)],
)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> ProjectResponse:
    try:
        return manager.create_project(payload, owner_id=current_user.user_id)
    except PathValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("", response_model=List[ProjectResponse])
async def list_projects(
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> List[ProjectResponse]:
    return manager.list_projects(owner_id=current_user.user_id)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> ProjectResponse:
    try:
        return manager.get_project(project_id, owner_id=current_user.user_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{project_id}/files", response_model=List[FileNode])
async def list_project_files(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> List[FileNode]:
    try:
        manager.get_project(project_id, owner_id=current_user.user_id)
        return manager.list_files(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PathValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{project_id}/file", response_model=FileContentResponse)
async def read_project_file(
    project_id: str,
    path: str = Query(..., min_length=1),
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> FileContentResponse:
    try:
        manager.get_project(project_id, owner_id=current_user.user_id)
        content, size_bytes = manager.read_file(project_id, path)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PathValidationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return FileContentResponse(
        path=path,
        name=Path(path).name,
        content=content,
        size_bytes=size_bytes,
    )


@router.get("/{project_id}/languages", response_model=ProjectLanguageReport)
async def get_project_languages(
    project_id: str,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> ProjectLanguageReport:
    try:
        project = manager.get_project(project_id, owner_id=current_user.user_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    registry = get_language_registry()
    total_files, languages = registry.analyze_project(Path(project.workspace_path))
    return ProjectLanguageReport(
        project_id=project_id,
        total_files=total_files,
        languages=languages,
    )
