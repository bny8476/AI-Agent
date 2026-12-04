from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    workspace_path: str = Field(..., min_length=1)
    repository: Optional[str] = None
    branch: str = "main"


class ProjectResponse(BaseModel):
    project_id: str
    owner_id: str = "local-user"
    name: str
    workspace_path: str
    repository: Optional[str] = None
    branch: str
    index_status: Literal["not_indexed", "indexing", "complete", "error"] = "not_indexed"
    created_at: datetime
    updated_at: datetime


class FileNode(BaseModel):
    name: str
    path: str
    type: Literal["file", "directory"]
    children: Optional[List["FileNode"]] = None


class FileContentResponse(BaseModel):
    path: str
    name: str
    content: str
    size_bytes: int
