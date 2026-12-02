import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from backend.app.models.project import FileNode, ProjectCreate, ProjectResponse
from backend.app.security.path_validator import PathValidationError, PathValidator


class ProjectNotFoundError(Exception):
    """Raised when a project_id does not exist."""


class ProjectManager:
    """Manages registered project workspaces."""

    def __init__(self, storage_path: Path | None = None) -> None:
        default_dir = Path(__file__).resolve().parents[3] / "data" / "projects"
        self._storage_path = storage_path or (default_dir / "projects.json")
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._projects: Dict[str, ProjectResponse] = {}
        self._load()

    def _load(self) -> None:
        if not self._storage_path.exists():
            return
        raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        for item in raw:
            proj = ProjectResponse.model_validate(item)
            self._projects[proj.project_id] = proj

    def _save(self) -> None:
        data = [p.model_dump(mode="json") for p in self._projects.values()]
        self._storage_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def create_project(self, payload: ProjectCreate) -> ProjectResponse:
        # Validate workspace exists
        validator = PathValidator(payload.workspace_path)
        now = datetime.now(timezone.utc)
        project = ProjectResponse(
            project_id=str(uuid.uuid4())[:8],
            name=payload.name.strip(),
            workspace_path=str(validator.root),
            repository=payload.repository,
            branch=payload.branch,
            index_status="not_indexed",
            created_at=now,
            updated_at=now,
        )
        self._projects[project.project_id] = project
        self._save()
        return project

    def list_projects(self) -> List[ProjectResponse]:
        return list(self._projects.values())

    def get_project(self, project_id: str) -> ProjectResponse:
        project = self._projects.get(project_id)
        if not project:
            raise ProjectNotFoundError(f"Project '{project_id}' not found.")
        return project

    def list_files(self, project_id: str, max_depth: int = 4) -> List[FileNode]:
        project = self.get_project(project_id)
        validator = PathValidator(project.workspace_path)
        return self._scan_dir(validator.root, validator.root, validator, depth=0, max_depth=max_depth)

    def _scan_dir(
        self,
        current: Path,
        root: Path,
        validator: PathValidator,
        depth: int,
        max_depth: int,
    ) -> List[FileNode]:
        if depth >= max_depth:
            return []
        nodes: List[FileNode] = []
        try:
            entries = sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            return []

        for entry in entries:
            if entry.is_dir():
                if validator.is_ignored_dir(entry.name):
                    continue
                rel = entry.relative_to(root).as_posix()
                children = self._scan_dir(entry, root, validator, depth + 1, max_depth)
                nodes.append(FileNode(name=entry.name, path=rel, type="directory", children=children))
            else:
                try:
                    validator.resolve_safe_path(entry.relative_to(root).as_posix())
                except PathValidationError:
                    continue
                rel = entry.relative_to(root).as_posix()
                nodes.append(FileNode(name=entry.name, path=rel, type="file"))
        return nodes

    def read_file(self, project_id: str, relative_path: str) -> tuple[str, int]:
        project = self.get_project(project_id)
        validator = PathValidator(project.workspace_path)
        target = validator.resolve_safe_path(relative_path)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File not found: {relative_path}")
        content = target.read_text(encoding="utf-8", errors="replace")
        return content, target.stat().st_size
