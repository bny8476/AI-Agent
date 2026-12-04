import difflib
import hashlib
import os
from pathlib import Path
import tempfile
from typing import List

from pydantic import BaseModel

from backend.app.projects.manager import ProjectManager
from backend.app.security.path_validator import PathValidationError, PathValidator


class StaleFileError(Exception):
    """Raised when the target file changed since the proposal was created."""


class FileChangeInput(BaseModel):
    path: str
    proposed_content: str
    summary: str = ""


class FileChangeProposal(BaseModel):
    project_id: str
    path: str
    original_hash: str
    proposed_content: str
    summary: str
    diff: str


class ApplyChangeInput(BaseModel):
    path: str
    original_hash: str
    proposed_content: str


class ApplyResult(BaseModel):
    applied: List[str]
    failed: List[str]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def propose_file_changes(
    project_id: str,
    changes: List[FileChangeInput],
    owner_id: str,
    manager: ProjectManager | None = None,
) -> List[FileChangeProposal]:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)
    validator = PathValidator(project.workspace_path)

    proposals: List[FileChangeProposal] = []
    for ch in changes:
        target = validator.validate_file(ch.path)
        original = target.read_text(encoding="utf-8")
        diff_lines = difflib.unified_diff(
            original.splitlines(keepends=True),
            ch.proposed_content.splitlines(keepends=True),
            fromfile=f"a/{ch.path}",
            tofile=f"b/{ch.path}",
        )
        proposals.append(
            FileChangeProposal(
                project_id=project_id,
                path=ch.path,
                original_hash=_sha256(original),
                proposed_content=ch.proposed_content,
                summary=ch.summary or f"Update {ch.path}",
                diff="".join(diff_lines),
            )
        )
    return proposals


def apply_file_changes(
    project_id: str,
    changes: List[ApplyChangeInput],
    owner_id: str,
    manager: ProjectManager | None = None,
) -> ApplyResult:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)
    validator = PathValidator(project.workspace_path)

    applied: List[str] = []
    failed: List[str] = []

    for ch in changes:
        try:
            target = validator.validate_file(ch.path)
            current = target.read_text(encoding="utf-8")
            if _sha256(current) != ch.original_hash:
                raise StaleFileError(
                    f"Stale proposal for '{ch.path}': file was modified since proposal."
                )
            # Atomic write via temp file in same directory
            fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp_edit_")
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(ch.proposed_content)
                os.replace(tmp_name, target)
            except Exception:
                if Path(tmp_name).exists():
                    Path(tmp_name).unlink(missing_ok=True)
                raise
            applied.append(ch.path)
        except (PathValidationError, StaleFileError, OSError):
            failed.append(ch.path)

    return ApplyResult(applied=applied, failed=failed)
