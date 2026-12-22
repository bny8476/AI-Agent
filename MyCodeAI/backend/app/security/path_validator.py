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
    "id_ecdsa",
    "id_dsa",
    ".git-credentials",
    ".netrc",
    "credentials.json",
    "secrets.json",
}

SENSITIVE_EXTENSIONS: Set[str] = {".pem", ".key", ".p12", ".pfx", ".dump"}

BINARY_EXTENSIONS: Set[str] = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".svg",
    ".pdf", ".zip", ".tar", ".gz", ".exe", ".dll", ".so", ".pyc",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3",
}

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

RESTRICTED_SYSTEM_PREFIXES = (
    "c:\\windows",
    "c:\\program files",
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/system",
)


class PathValidationError(Exception):
    """Raised when a path escapes the workspace or targets a blocked resource."""


class PathValidator:
    """Validates that all file paths stay within a project's workspace root."""

    def __init__(self, workspace_root: str | Path) -> None:
        self.root = Path(workspace_root).resolve()
        if not self.root.exists() or not self.root.is_dir():
            raise PathValidationError(f"Workspace directory does not exist: {self.root}")
        root_lower = str(self.root).lower()
        if any(root_lower == p or root_lower.startswith(p + "\\") or root_lower.startswith(p + "/") for p in RESTRICTED_SYSTEM_PREFIXES):
            raise PathValidationError(f"Access denied: '{self.root}' is a restricted system directory.")

    def resolve_safe_path(self, relative_path: str = "") -> Path:
        """Resolve a relative path inside the workspace and reject escapes or secrets."""
        raw = Path(relative_path)
        if raw.is_absolute():
            candidate = raw.resolve()
        else:
            candidate = (self.root / raw).resolve()

        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise PathValidationError(
                f"Access denied: path '{relative_path}' is outside the workspace."
            ) from exc

        if (
            candidate.name in SENSITIVE_FILENAMES
            or (candidate.name.startswith(".env.") and candidate.name != ".env.example")
            or candidate.suffix.lower() in SENSITIVE_EXTENSIONS
        ):
            raise PathValidationError(
                f"Access denied: '{candidate.name}' is a protected secret file."
            )

        return candidate

    def validate_file(self, relative_path: str, max_bytes: int = MAX_FILE_SIZE_BYTES) -> Path:
        """Validate a file path for safe text reading (exists, is file, non-binary, within size limit)."""
        candidate = self.resolve_safe_path(relative_path)
        if not candidate.exists() or not candidate.is_file():
            raise PathValidationError(f"File does not exist: '{relative_path}'")
        if candidate.suffix.lower() in BINARY_EXTENSIONS:
            raise PathValidationError(f"Access denied: '{candidate.name}' is a binary file.")
        if candidate.stat().st_size > max_bytes:
            raise PathValidationError(f"Access denied: '{candidate.name}' exceeds max file size.")
        return candidate

    def validate_directory(self, directory_path: Path) -> bool:
        """Return True if directory (including symlink target) resolves inside workspace root."""
        try:
            resolved = directory_path.resolve()
            resolved.relative_to(self.root)
            return resolved.is_dir()
        except (ValueError, OSError):
            return False

    @staticmethod
    def is_ignored_dir(name: str) -> bool:
        return name in DEFAULT_IGNORED_DIRS
