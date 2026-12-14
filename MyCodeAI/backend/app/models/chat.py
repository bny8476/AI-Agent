from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ChatMessageSchema(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1, max_length=32000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=32000)
    history: List[ChatMessageSchema] = Field(default_factory=list)
    mode: Literal["chat", "codex"] = "codex"
    project_id: Optional[str] = None
    workspace_token: Optional[str] = None
    web_search: bool = False
    rag_mode: Literal["off", "documents", "code", "all"] = "off"
    rag_document_id: Optional[str] = None


class WebSearchSourceSchema(BaseModel):
    title: str
    url: str
    snippet: str = ""
    source: str = ""


class ChatResponse(BaseModel):
    reply: str
    model: str
    provider: str
    usage: Dict[str, Any] = Field(default_factory=dict)
    request_id: str
    web_search_used: bool = False
    sources: List[WebSearchSourceSchema] = Field(default_factory=list)
    web_search_error: Optional[str] = None
    workspace_excerpts: Optional[List[Dict[str, Any]]] = None
    rag_used: bool = False
    rag_error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    app_name: str
    provider: str
    model: str
