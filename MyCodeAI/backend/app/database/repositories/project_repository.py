import json
import uuid
from pathlib import Path
from typing import List, Optional

from sqlalchemy.orm import Session

from backend.app.database.models import Project, User


class ProjectRepository:
    """Data-access layer for persistent projects."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create_project(
        self,
        name: str,
        workspace_path: str,
        user_id: str = "local-user",
    ) -> Project:
        proj = Project(
            project_id=str(uuid.uuid4())[:8],
            user_id=user_id,
            name=name.strip(),
            workspace_path=workspace_path,
        )
        self._db.add(proj)
        self._db.commit()
        self._db.refresh(proj)
        return proj

    def list_projects(self) -> List[Project]:
        return self._db.query(Project).order_by(Project.created_at.desc()).all()

    def get_project(self, project_id: str) -> Optional[Project]:
        return self._db.query(Project).filter(Project.project_id == project_id).first()

    def delete_project(self, project_id: str) -> bool:
        proj = self.get_project(project_id)
        if proj is None:
            return False
        self._db.delete(proj)
        self._db.commit()
        return True

    def migrate_from_json(self, json_path: Path, default_owner_id: str) -> int:
        """Idempotently migrate projects.json records into SQLite."""
        if not json_path.exists():
            return 0
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        migrated = 0
        for item in raw:
            pid = item.get("project_id")
            if not pid or self.get_project(pid) is not None:
                continue
            uid = item.get("owner_id") or default_owner_id
            if self._db.get(User, uid) is None:
                continue
            proj = Project(
                project_id=pid,
                user_id=uid,
                name=item.get("name", "Migrated Project"),
                workspace_path=item.get("workspace_path", ""),
            )
            self._db.add(proj)
            migrated += 1
        if migrated:
            self._db.commit()
        return migrated
