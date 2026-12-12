from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.app.models.chat import ChatRequest, WebSearchSourceSchema


@dataclass
class ToolInput:
    """Inputs passed to a deterministic ChatGPT Mode tool handler."""

    request: ChatRequest
    user_id: str
    request_id: str
    settings: Any
    retrieval: Any = None
    manager: Any = None


@dataclass
class ToolResult:
    """Normalized output returned by a ChatGPT Mode tool handler."""

    context: Optional[str] = None
    blocks: List[str] = field(default_factory=list)
    sources: List[WebSearchSourceSchema] = field(default_factory=list)
    used: bool = False
    error: Optional[str] = None


ToolHandler = Callable[[ToolInput], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    """Descriptor for a registered ChatGPT Mode tool."""

    name: str
    description: str
    handler: ToolHandler


class ToolRegistry:
    """Lightweight registry for deterministic ChatGPT Mode tools."""

    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Tool '{spec.name}' is already registered.")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise KeyError(f"Unknown tool '{name}'.")
        return self._tools[name]

    def list_names(self) -> List[str]:
        return list(self._tools.keys())

    @staticmethod
    def select_tools(request: ChatRequest) -> List[str]:
        """Deterministically select tools from request flags (web_search first, then rag)."""
        selected: List[str] = []
        if request.web_search:
            selected.append("web_search")
        if request.rag_mode != "off":
            selected.append("rag")
        return selected
