from pathlib import Path
from typing import Set

DEFAULT_IGNORED_DIRS: Set[str] = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".pytest_cache",
}

SENSITIVE_FILENAMES: Set[str] = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
}


class PathValidationError(Exception):
    """Raised when a path escapes the workspace or targets a blocked resource."""


class PathValidator:
    """Validates that all file paths stay within a project's workspace root."""

    def __init__(self, workspace_root: str | Path) -> None:
        self.root = Path(workspace_root).resolve()
        if not self.root.exists() or not self.root.is_dir():
            raise PathValidationError(f"Workspace directory does not exist: {self.root}")

    def resolve_safe_path(self, relative_path: str = "") -> Path:
        """Resolve a relative path inside the workspace and reject escapes or secrets."""
        candidate = (self.root / relative_path).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise PathValidationError(
                f"Access denied: path '{relative_path}' is outside the workspace."
            ) from exc

        if candidate.name in SENSITIVE_FILENAMES or candidate.name.startswith(".env."):
            raise PathValidationError(
                f"Access denied: '{candidate.name}' is a protected secret file."
            )

        return candidate

    @staticmethod
    def is_ignored_dir(name: str) -> bool:
        return name in DEFAULT_IGNORED_DIRS
