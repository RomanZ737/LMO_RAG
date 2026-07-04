"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue

from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.fulltext_search import FullTextSearchService
from app.core.config import settings
from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/search", tags=["Search"])


# ------------------ Вспомогательная функция для исправления кодировки ------------------
def _fix_encoding(text: str) -> str:
    """
    Попытка исправить кодировку текста, если он пришёл в неправильной кодировке.
    Если текст уже корректный UTF-8, возвращаем как есть.
    Иначе пробуем перекодировать из Latin-1 в UTF-8.
    """
    if not text:
        return text
    try:
        # Проверяем, можно ли закодировать в UTF-8 без ошибок
        text.encode('utf-8')
        return text
    except UnicodeEncodeError:
        # Если не удаётся, пробуем декодировать как Latin-1 и затем в UTF-8
        try:
            return text.encode('latin-1').decode('utf-8')
        except Exception:
            return text


# ------------------ Модели данных ------------------
class SearchQuery(BaseModel):
    query: str
    top_k: int = 10
    offset: int = 0
    workspace_id: Optional[int] = None
    document_type: Optional[str] = None
    search_type: str = "hybrid"  # "semantic", "fulltext", "hybrid"


class SearchResultItem(BaseModel):
    text: str
    score: float
    metadata: dict


class SearchResponse(BaseModel):
    total: int
    results: List[SearchResultItem]


# ------------------ RRF (Reciprocal Rank Fusion) ------------------
def reciprocal_rank_fusion(
    semantic_results: List[tuple],
    fulltext_results: List[tuple],
    k: int = 60,
    top_k: int = 10
) -> List[dict]:
    """Объединяет результаты через RRF."""
    scores = {}
    for rank, (item, score) in enumerate(semantic_results, start=1):
        doc_id = item.get("id") or item.get("payload", {}).get("id")
        key = f"semantic_{doc_id}" if doc_id else f"semantic_{rank}"
        scores[key] = scores.get(key, 0) + 1.0 / (k + rank)
        scores[f"data_{key}"] = {"item": item, "score": score, "source": "semantic"}

    for rank, (item, score) in enumerate(fulltext_results, start=1):
        doc_id = item.get("id")
        key = f"fulltext_{doc_id}" if doc_id else f"fulltext_{rank}"
        scores[key] = scores.get(key, 0) + 1.0 / (k + rank)
        scores[f"data_{key}"] = {"item": item, "score": score, "source": "fulltext"}

    # Сортируем по объединённому скору
    sorted_keys = sorted(
        [k for k in scores if k.startswith(("semantic_", "fulltext_"))],
        key=lambda x: scores[x],
        reverse=True
    )

    results = []
    for key in sorted_keys[:top_k]:
        data_key = f"data_{key}"
        if data_key in scores:
            data = scores[data_key]
            item = data["item"]
            if data["source"] == "semantic":
                # item из Qdrant
                payload = item.get("payload", {})
                results.append({
                    "text": _fix_encoding(payload.get("text", "")),
                    "score": data["score"],
                    "metadata": payload
                })
            else:
                # item из PostgreSQL
                results.append({
                    "text": _fix_encoding(item.get("text", "")),
                    "score": data["score"],
                    "metadata": item.get("metadata", {})
                })
    return results


# ------------------ Эндпоинт поиска ------------------
@router.post("/", response_model=SearchResponse)
async def search(
    search_query: SearchQuery,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        # 1. Семантический поиск (если не отключён)
        semantic_results = []
        if search_query.search_type in ("semantic", "hybrid"):
            embedder = BGEM3EmbeddingService()
            query_vector = embedder.embed_text(search_query.query)

            client = QdrantClient(
                host=settings.QDRANT_HOST,
                port=settings.QDRANT_PORT,
            )

            must_conditions = []
            if search_query.workspace_id is not None:
                must_conditions.append(
                    FieldCondition(
                        key="workspace_id",
                        match=MatchValue(value=search_query.workspace_id),
                    )
                )
            if search_query.document_type is not None:
                must_conditions.append(
                    FieldCondition(
                        key="document_type",
                        match=MatchValue(value=search_query.document_type),
                    )
                )

            filter_condition = Filter(must=must_conditions) if must_conditions else None

            search_result = client.query_points(
                collection_name=settings.QDRANT_COLLECTION_NAME,
                query=query_vector,
                limit=search_query.top_k,
                offset=search_query.offset,
                query_filter=filter_condition,
                with_payload=True,
            )

            for point in search_result.points:
                semantic_results.append(({"payload": point.payload}, point.score))

        # 2. Полнотекстовый поиск (если не отключён)
        fulltext_results = []
        if search_query.search_type in ("fulltext", "hybrid"):
            fts = FullTextSearchService(db)
            items, total = await fts.search(
                query=search_query.query,
                workspace_id=search_query.workspace_id,
                document_type=search_query.document_type,
                limit=search_query.top_k,
                offset=search_query.offset,
            )
            fulltext_results = [(item, item.get("score", 0)) for item in items]

        # 3. Объединение результатов
        if search_query.search_type == "semantic":
            combined = []
            for item, score in semantic_results:
                payload = item.get("payload", {})
                combined.append({
                    "text": _fix_encoding(payload.get("text", "")),
                    "score": score,
                    "metadata": payload,
                })
            total = len(combined)
        elif search_query.search_type == "fulltext":
            combined = []
            for item, _ in fulltext_results:
                combined.append({
                    "text": _fix_encoding(item.get("text", "")),
                    "score": item.get("score", 0),
                    "metadata": item.get("metadata", {}),
                })
            total = len(combined)
        else:  # hybrid
            combined = reciprocal_rank_fusion(
                semantic_results,
                fulltext_results,
                k=60,
                top_k=search_query.top_k
            )
            total = len(combined)

        # Формируем финальный ответ
        items = [
            SearchResultItem(
                text=res["text"],
                score=res["score"],
                metadata=res["metadata"],
            )
            for res in combined
        ]

        return SearchResponse(
            total=total,
            results=items
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))