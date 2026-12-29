import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from backend.app.security.command_runner import run_safe_command, run_safe_command_async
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


def _require_str(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"Argument '{field}' must be a string.")
    return value


def _require_int_in_range(value: Any, field: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Argument '{field}' must be an integer.")
    if not (minimum <= value <= maximum):
        raise ValueError(f"Argument '{field}' must be between {minimum} and {maximum}.")
    return value


def _validate_tool_args(name: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    allowed_keys: Dict[str, set[str]] = {
        "search_files": {"query", "max_results"},
        "search_code": {"query", "case_sensitive", "max_results"},
        "search_symbols": {"query", "max_results"},
        "read_file": {"relative_path", "max_bytes"},
        "run_command": {"args", "timeout_seconds"},
    }
    expected = allowed_keys.get(name)
    if expected is not None:
        unexpected = set(kwargs.keys()) - expected
        if unexpected:
            raise ValueError(f"Unexpected argument(s) for tool '{name}': {sorted(unexpected)}")

    validated: Dict[str, Any] = {}
    if name == "search_files":
        if "query" in kwargs:
            validated["query"] = _require_str(kwargs["query"], "query")
        if "max_results" in kwargs:
            validated["max_results"] = _require_int_in_range(kwargs["max_results"], "max_results", 1, 200)
    elif name == "search_code":
        if "query" not in kwargs:
            raise ValueError("Missing required argument 'query' for tool 'search_code'.")
        validated["query"] = _require_str(kwargs["query"], "query")
        if "case_sensitive" in kwargs:
            if not isinstance(kwargs["case_sensitive"], bool):
                raise TypeError("Argument 'case_sensitive' must be a boolean.")
            validated["case_sensitive"] = kwargs["case_sensitive"]
        if "max_results" in kwargs:
            validated["max_results"] = _require_int_in_range(kwargs["max_results"], "max_results", 1, 200)
    elif name == "search_symbols":
        if "query" not in kwargs:
            raise ValueError("Missing required argument 'query' for tool 'search_symbols'.")
        validated["query"] = _require_str(kwargs["query"], "query")
        if "max_results" in kwargs:
            validated["max_results"] = _require_int_in_range(kwargs["max_results"], "max_results", 1, 200)
    elif name == "read_file":
        if "relative_path" not in kwargs:
            raise ValueError("Missing required argument 'relative_path' for tool 'read_file'.")
        validated["relative_path"] = _require_str(kwargs["relative_path"], "relative_path")
        if "max_bytes" in kwargs:
            validated["max_bytes"] = _require_int_in_range(kwargs["max_bytes"], "max_bytes", 1, 65_536)
    elif name == "run_command":
        if "args" not in kwargs:
            raise ValueError("Missing required argument 'args' for tool 'run_command'.")
        raw_args = kwargs["args"]
        if not isinstance(raw_args, list) or not raw_args or any(not isinstance(a, str) or a == "" for a in raw_args):
            raise ValueError("Argument 'args' must be a non-empty list of non-empty strings.")
        validated["args"] = raw_args
        if "timeout_seconds" in kwargs:
            validated["timeout_seconds"] = _require_int_in_range(kwargs["timeout_seconds"], "timeout_seconds", 1, 30)
    else:
        validated = dict(kwargs)

    return validated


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

    def _prepare_execution(
        self,
        name: str,
        *,
        approved: bool = False,
        **kwargs: Any,
    ) -> Tuple[ToolSpec, Dict[str, Any]]:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolNotFoundError(f"Tool '{name}' is not registered.")
        if spec.requires_approval and not approved:
            raise ToolApprovalRequiredError(
                f"Tool '{name}' requires explicit user approval before execution."
            )
        validated_kwargs = _validate_tool_args(name, kwargs)
        return spec, validated_kwargs

    def execute(
        self,
        name: str,
        workspace_root: str | Path,
        *,
        approved: bool = False,
        **kwargs: Any,
    ) -> Any:
        spec, validated_kwargs = self._prepare_execution(name, approved=approved, **kwargs)
        return spec.handler(workspace_root, **validated_kwargs)

    async def execute_async(
        self,
        name: str,
        workspace_root: str | Path,
        *,
        approved: bool = False,
        **kwargs: Any,
    ) -> Any:
        if name == "run_command":
            _, validated_kwargs = self._prepare_execution(name, approved=approved, **kwargs)
            return await run_safe_command_async(workspace_root, approved=approved, **validated_kwargs)
        return await asyncio.to_thread(self.execute, name, workspace_root, approved=approved, **kwargs)
