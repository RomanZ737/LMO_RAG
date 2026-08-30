from pydantic import BaseModel
from typing import Optional, List


class SearchQuery(BaseModel):
    query: str
    top_k: int = 10
    offset: int = 0
    workspace_id: Optional[int] = None
    workspace_ids: Optional[List[int]] = None
    document_type: Optional[str] = None
    document_ids: Optional[List[int]] = None
    search_type: str = "hybrid"


class SearchResultItem(BaseModel):
    text: str
    score: float
    metadata: dict


class SearchResponse(BaseModel):
    total: int
    results: List[SearchResultItem]