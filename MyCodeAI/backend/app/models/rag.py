from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class DocumentUploadResponse(BaseModel):
    document_id: str
    filename: str
    file_ext: str
    size_bytes: int
    version_id: str
    chunks_indexed: int
    stale_cleanup_failed: bool = False


class DocumentMetadataResponse(BaseModel):
    document_id: str
    filename: str
    file_ext: str
    size_bytes: int
    version_id: Optional[str] = None
    chunks_indexed: int
    created_at: datetime
    updated_at: datetime


class DocumentDeleteResponse(BaseModel):
    document_id: str
    chunks_deleted: int


class ProjectIndexResponse(BaseModel):
    project_id: str
    version_id: str
    chunks_indexed: int
    chunks_deleted: int
    stale_cleanup_failed: bool = False


class DocumentSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    document_ids: Optional[List[str]] = Field(default=None, max_length=50)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)


class ProjectSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)


class CombinedSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    mode: Literal["all", "documents", "code"] = "all"
    document_ids: Optional[List[str]] = Field(default=None, max_length=50)
    project_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)


class RAGSearchHit(BaseModel):
    id: str
    text: str
    metadata: Dict[str, Any]
    distance: float
    source_type: Literal["document", "code"]


class RAGSearchResponse(BaseModel):
    query: str
    total: int
    results: List[RAGSearchHit]
