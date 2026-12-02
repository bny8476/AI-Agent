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


class ChatResponse(BaseModel):
    reply: str
    model: str
    provider: str
    usage: Dict[str, Any] = Field(default_factory=dict)
    request_id: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    provider: str
    model: str
