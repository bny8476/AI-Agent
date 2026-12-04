from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.api.dependencies import get_project_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.models.search import SearchRequest, SearchResponse
from backend.app.projects.manager import ProjectManager, ProjectNotFoundError
from backend.app.tools.search.search_code import search_code
from backend.app.tools.search.search_files import search_files
from backend.app.tools.search.search_symbols import search_symbols

router = APIRouter(
    prefix="/api",
    tags=["search"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/search", response_model=SearchResponse)
async def search_workspace(
    request: SearchRequest,
    current_user: User = Depends(get_current_user),
    manager: ProjectManager = Depends(get_project_manager),
) -> SearchResponse:
    try:
        project = manager.get_project(request.project_id, owner_id=current_user.user_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if request.mode == "files":
        results = search_files(project.workspace_path, request.query, request.max_results)
    elif request.mode == "symbols":
        results = search_symbols(project.workspace_path, request.query, request.max_results)
    else:
        results = search_code(
            project.workspace_path,
            request.query,
            case_sensitive=request.case_sensitive,
            max_results=request.max_results,
        )

    return SearchResponse(
        mode=request.mode,
        query=request.query,
        total=len(results),
        results=[r.model_dump() for r in results],
    )
