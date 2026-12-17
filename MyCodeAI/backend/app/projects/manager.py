from pathlib import Path
from typing import List, Optional

from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.repositories.project_repository import ProjectRepository
from backend.app.models.project import FileNode, ProjectCreate, ProjectResponse
from backend.app.security.path_validator import PathValidationError, PathValidator


class ProjectNotFoundError(Exception):
    """Raised when a project_id does not exist."""


class ProjectManager:
    """Manages registered project workspaces backed by SQLite ProjectRepository."""

    def __init__(
        self,
        storage_path: Path | None = None,
        allowed_roots: Optional[List[str | Path]] = None,
    ) -> None:
        self._allowed_roots = [Path(r).resolve() for r in (allowed_roots or [])]
        init_db()

    def create_project(
        self, payload: ProjectCreate, owner_id: str = "local-user"
    ) -> ProjectResponse:
        # Validate workspace exists and is not a restricted system directory
        validator = PathValidator(payload.workspace_path)
        if self._allowed_roots:
            allowed = any(
                validator.root == root or root in validator.root.parents
                for root in self._allowed_roots
            )
            if not allowed:
                raise PathValidationError(
                    f"Workspace '{validator.root}' is outside approved workspace roots."
                )
        db = SessionLocal()
        try:
            row = ProjectRepository(db).create_project(
                name=payload.name.strip(),
                workspace_path=str(validator.root),
                user_id=owner_id,
            )
            return ProjectResponse(
                project_id=row.project_id,
                owner_id=row.user_id,
                name=row.name,
                workspace_path=row.workspace_path,
                repository=payload.repository,
                branch=payload.branch,
                index_status="not_indexed",
                created_at=row.created_at,
                updated_at=row.created_at,
            )
        finally:
            db.close()

    def list_projects(self, owner_id: Optional[str] = None) -> List[ProjectResponse]:
        db = SessionLocal()
        try:
            rows = ProjectRepository(db).list_projects()
            if owner_id is not None:
                rows = [r for r in rows if r.user_id == owner_id]
            return [
                ProjectResponse(
                    project_id=r.project_id,
                    owner_id=r.user_id,
                    name=r.name,
                    workspace_path=r.workspace_path,
                    branch="main",
                    index_status="not_indexed",
                    created_at=r.created_at,
                    updated_at=r.created_at,
                )
                for r in rows
            ]
        finally:
            db.close()

    def get_project(
        self, project_id: str, owner_id: Optional[str] = None
    ) -> ProjectResponse:
        db = SessionLocal()
        try:
            row = ProjectRepository(db).get_project(project_id)
            if row is None or (owner_id is not None and row.user_id != owner_id):
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")
            return ProjectResponse(
                project_id=row.project_id,
                owner_id=row.user_id,
                name=row.name,
                workspace_path=row.workspace_path,
                branch="main",
                index_status="not_indexed",
                created_at=row.created_at,
                updated_at=row.created_at,
            )
        finally:
            db.close()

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
            if entry.is_symlink():
                try:
                    resolved = entry.resolve()
                    resolved.relative_to(root)
                except (OSError, ValueError):
                    continue
                if entry.is_dir():
                    continue
            if entry.is_dir():
                if validator.is_ignored_dir(entry.name):
                    continue
                rel = entry.relative_to(root).as_posix()
                children = self._scan_dir(entry, root, validator, depth + 1, max_depth)
                nodes.append(FileNode(name=entry.name, path=rel, type="directory", children=children))
            else:
                try:
                    validator.resolve_safe_path(entry.relative_to(root).as_posix())
                except (PathValidationError, OSError):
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
        target = validator.validate_file(relative_path)
        content = target.read_text(encoding="utf-8", errors="replace")
        return content, target.stat().st_size
