"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
Поддерживает фильтрацию по нескольким workspace, типам документов и конкретным документам.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue, MatchAny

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
    if not text:
        return text
    try:
        text.encode('utf-8')
        return text
    except UnicodeEncodeError:
        try:
            return text.encode('latin-1').decode('utf-8')
        except Exception:
            return text


# ------------------ Модели данных ------------------
class SearchQuery(BaseModel):
    query: str
    top_k: int = 10
    offset: int = 0
    workspace_id: Optional[int] = None            # для обратной совместимости (один ID)
    workspace_ids: Optional[List[int]] = None     # новый: список ID
    document_type: Optional[str] = None
    document_ids: Optional[List[int]] = None      # новый: список ID документов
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
                payload = item.get("payload", {})
                results.append({
                    "text": _fix_encoding(payload.get("text", "")),
                    "score": data["score"],
                    "metadata": payload
                })
            else:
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

            # --- Формируем фильтр для Qdrant ---
            must_conditions = []

            # Поддержка как одного workspace_id, так и списка workspace_ids
            if search_query.workspace_ids:
                # Если передан список, используем его
                must_conditions.append(
                    FieldCondition(
                        key="workspace_id",
                        match=MatchAny(any=search_query.workspace_ids),
                    )
                )
            elif search_query.workspace_id is not None:
                # Иначе используем одиночный (для обратной совместимости)
                must_conditions.append(
                    FieldCondition(
                        key="workspace_id",
                        match=MatchValue(value=search_query.workspace_id),
                    )
                )

            if search_query.document_type:
                must_conditions.append(
                    FieldCondition(
                        key="document_type",
                        match=MatchValue(value=search_query.document_type),
                    )
                )
            if search_query.document_ids:
                must_conditions.append(
                    FieldCondition(
                        key="document_id",
                        match=MatchAny(any=search_query.document_ids),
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
            # Передаём workspace_ids (если есть), document_ids и т.д.
            items, total = await fts.search(
                query=search_query.query,
                workspace_ids=search_query.workspace_ids or (
                    [search_query.workspace_id] if search_query.workspace_id else None
                ),
                document_type=search_query.document_type,
                document_ids=search_query.document_ids,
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