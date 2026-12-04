from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List

from backend.app.security.command_runner import run_safe_command
from backend.app.security.path_validator import PathValidator
from backend.app.tools.search.search_code import search_code
from backend.app.tools.search.search_files import iter_workspace_files
from backend.app.tools.search.search_symbols import search_symbols


class ToolNotFoundError(Exception):
    """Raised when a requested tool is not registered."""


class ToolApprovalRequiredError(Exception):
    """Raised when a tool requires explicit user approval before execution."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    requires_approval: bool
    handler: Callable[..., Any]


def _search_files_tool(workspace_root: str | Path, query: str = "", max_results: int = 50) -> List[str]:
    needle = query.strip().lower()
    results: List[str] = []
    for _, rel in iter_workspace_files(workspace_root):
        if not needle or needle in rel.lower():
            results.append(rel)
            if len(results) >= max_results:
                break
    return results


def _read_file_tool(workspace_root: str | Path, relative_path: str, max_bytes: int = 32_768) -> str:
    validator = PathValidator(workspace_root)
    target = validator.validate_file(relative_path)
    raw = target.read_bytes()[:max_bytes]
    return raw.decode("utf-8", errors="replace")


class ToolRegistry:
    """Registers and safely executes workspace-scoped Codex tools."""

    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(
            ToolSpec(
                name="search_files",
                description="List or search non-ignored files in the project workspace.",
                requires_approval=False,
                handler=_search_files_tool,
            )
        )
        self.register(
            ToolSpec(
                name="search_code",
                description="Search for matching lines across source files in the workspace.",
                requires_approval=False,
                handler=search_code,
            )
        )
        self.register(
            ToolSpec(
                name="search_symbols",
                description="Search functions, classes, and symbols across workspace files.",
                requires_approval=False,
                handler=search_symbols,
            )
        )
        self.register(
            ToolSpec(
                name="read_file",
                description="Safely read a source file within the validated workspace.",
                requires_approval=False,
                handler=_read_file_tool,
            )
        )
        self.register(
            ToolSpec(
                name="run_command",
                description="Run an allowlisted development command (e.g. pytest, git) inside the workspace.",
                requires_approval=False,
                handler=run_safe_command,
            )
        )

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def list_tools(self) -> List[ToolSpec]:
        return list(self._tools.values())

    def execute(
        self,
        name: str,
        workspace_root: str | Path,
        *,
        approved: bool = False,
        **kwargs: Any,
    ) -> Any:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolNotFoundError(f"Tool '{name}' is not registered.")
        if spec.requires_approval and not approved:
            raise ToolApprovalRequiredError(
                f"Tool '{name}' requires explicit user approval before execution."
            )
        return spec.handler(workspace_root, **kwargs)
