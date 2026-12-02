from typing import Any, List, Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    query: str = Field(..., min_length=1, max_length=500)
    mode: Literal["code", "files", "symbols"] = "code"
    case_sensitive: bool = False
    max_results: int = Field(default=50, ge=1, le=200)


class SearchResponse(BaseModel):
    mode: Literal["code", "files", "symbols"]
    query: str
    total: int
    results: List[Any]
