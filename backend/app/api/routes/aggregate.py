"""
Aggregate routes.

Эндпоинт для агрегации результатов поиска через LLM.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from app.services.llm.aggregation import AggregationService

router = APIRouter(prefix="/aggregate", tags=["Aggregate"])


class AggregateRequest(BaseModel):
    query: str
    results: List[Dict[str, Any]]
    workspace_descriptions: Optional[List[str]] = None
    search_type: str = "hybrid"


class AggregateResponse(BaseModel):
    aggregated_answer: str           # Markdown (сырой)
    aggregated_answer_html: str      # HTML (для отображения)


@router.post("/", response_model=AggregateResponse)
async def aggregate(request: AggregateRequest):
    """
    Принимает результаты поиска и возвращает агрегированный ответ в двух форматах:
    - aggregated_answer: Markdown-разметка
    - aggregated_answer_html: преобразованный HTML
    """
    try:
        service = AggregationService()
        markdown_answer, html_answer = service.aggregate(
            query=request.query,
            results=request.results,
            workspace_descriptions=request.workspace_descriptions or [],
            search_type=request.search_type,
        )
        return AggregateResponse(
            aggregated_answer=markdown_answer,
            aggregated_answer_html=html_answer,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))