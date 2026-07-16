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
from app.services.chunk_storage import ChunkStorageService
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
    workspace_id: Optional[int] = None
    workspace_ids: Optional[List[int]] = None
    document_type: Optional[str] = None
    document_ids: Optional[List[int]] = None
    search_type: str = "hybrid"  # "semantic", "fulltext", "hybrid"


class SearchResultItem(BaseModel):
    text: str
    score: float
    metadata: dict


class SearchResponse(BaseModel):
    total: int
    results: List[SearchResultItem]


# ------------------ RRF (Reciprocal Rank Fusion) с весами и дедупликацией ------------------
def reciprocal_rank_fusion(
    semantic_results: List[tuple],
    fulltext_results: List[tuple],
    k: int = 60,
    top_k: int = 10,
    text_weight: float = 0.7,
    vector_weight: float = 0.7,
) -> List[dict]:
    """Объединяет результаты через RRF с весами для текстового и векторного поиска, удаляя дубли."""
    scores = {}
    # Собираем все результаты в словарь с ключами для дедупликации
    for rank, (item, score) in enumerate(semantic_results, start=1):
        payload = item.get("payload", {})
        # Уникальный идентификатор: document_id + revision_id + chunk_index
        doc_id = payload.get("document_id")
        rev_id = payload.get("revision_id")
        chunk_idx = payload.get("chunk_index")
        uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else f"semantic_{rank}"
        # Если такой uid уже есть, обновляем score (суммируем)
        if uid not in scores:
            scores[uid] = 0.0
        scores[uid] += vector_weight / (k + rank)
        # Сохраняем данные
        if f"data_{uid}" not in scores:
            scores[f"data_{uid}"] = {"item": item, "score": score, "source": "semantic"}

    for rank, (item, score) in enumerate(fulltext_results, start=1):
        meta = item.get("metadata", {})
        doc_id = meta.get("document_id")
        rev_id = meta.get("revision_id")
        chunk_idx = meta.get("chunk_index")
        uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else f"fulltext_{rank}"
        if uid not in scores:
            scores[uid] = 0.0
        scores[uid] += text_weight / (k + rank)
        if f"data_{uid}" not in scores:
            scores[f"data_{uid}"] = {"item": item, "score": score, "source": "fulltext"}

    # Сортируем по суммарному score
    sorted_uids = sorted([uid for uid in scores if not uid.startswith("data_")], key=lambda x: scores[x], reverse=True)
    # Формируем результаты, берём top_k
    results = []
    for uid in sorted_uids[:top_k]:
        data_key = f"data_{uid}"
        if data_key in scores:
            data = scores[data_key]
            item = data["item"]
            if data["source"] == "semantic":
                payload = item.get("payload", {})
                results.append({
                    "text": _fix_encoding(payload.get("text", "")),
                    "score": scores[uid],  # итоговый score RRF
                    "metadata": payload
                })
            else:
                results.append({
                    "text": _fix_encoding(item.get("text", "")),
                    "score": scores[uid],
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
        # 1. Семантический поиск
        semantic_results = []
        if search_query.search_type in ("semantic", "hybrid"):
            embedder = BGEM3EmbeddingService()
            query_vector = embedder.embed_text(search_query.query)

            client = QdrantClient(
                host=settings.QDRANT_HOST,
                port=settings.QDRANT_PORT,
            )

            must_conditions = []

            if search_query.workspace_ids:
                must_conditions.append(
                    FieldCondition(
                        key="workspace_id",
                        match=MatchAny(any=search_query.workspace_ids),
                    )
                )
            elif search_query.workspace_id is not None:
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
                limit=search_query.top_k if search_query.top_k else settings.DEFAULT_SEARCH_TOP_K,
                offset=search_query.offset,
                query_filter=filter_condition,
                with_payload=True,
            )

            for point in search_result.points:
                semantic_results.append(({"payload": point.payload}, point.score))

        # 2. Полнотекстовый поиск
        fulltext_results = []
        if search_query.search_type in ("fulltext", "hybrid"):
            fts = FullTextSearchService(db)
            items, total = await fts.search(
                query=search_query.query,
                workspace_ids=search_query.workspace_ids or (
                    [search_query.workspace_id] if search_query.workspace_id else None
                ),
                document_type=search_query.document_type,
                document_ids=search_query.document_ids,
                limit=search_query.top_k if search_query.top_k else settings.DEFAULT_SEARCH_TOP_K,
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
                k=settings.RRF_K,
                top_k=search_query.top_k if search_query.top_k else settings.DEFAULT_SEARCH_TOP_K,
                text_weight=settings.RRF_TEXT_WEIGHT,
                vector_weight=settings.RRF_VECTOR_WEIGHT,
            )
            total = len(combined)

        # 4. Фильтрация по score
        threshold = settings.SEARCH_SCORE_THRESHOLD
        if threshold > 0:
            combined = [res for res in combined if res["score"] >= threshold]
            total = len(combined)

        # 5. Расширение контекста: добавление соседних чанков (только для semantic/hybrid)
        if search_query.search_type != "fulltext":
            chunk_storage = ChunkStorageService(db)
            expanded_results = []
            seen_ids = set()
            window = settings.NEIGHBOR_WINDOW

            # Сначала добавляем все основные результаты, запоминая их uid
            for res in combined:
                meta = res.get("metadata", {})
                doc_id = meta.get("document_id")
                rev_id = meta.get("revision_id")
                chunk_idx = meta.get("chunk_index")
                uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else None
                if uid:
                    seen_ids.add(uid)
                expanded_results.append(res)

            # Затем для каждого основного результата добавляем соседей, если их нет в seen_ids
            for res in combined:
                meta = res.get("metadata", {})
                doc_id = meta.get("document_id")
                rev_id = meta.get("revision_id")
                chunk_idx = meta.get("chunk_index")
                if doc_id and rev_id and chunk_idx is not None:
                    neighbors = await chunk_storage.get_neighbor_chunks(
                        document_id=doc_id,
                        revision_id=rev_id,
                        chunk_index=chunk_idx,
                        window=window,
                    )
                    for neighbor in neighbors:
                        n_meta = neighbor.get("metadata", {})
                        n_doc_id = n_meta.get("document_id")
                        n_rev_id = n_meta.get("revision_id")
                        n_chunk_idx = n_meta.get("chunk_index")
                        n_uid = f"{n_doc_id}_{n_rev_id}_{n_chunk_idx}" if n_doc_id and n_rev_id and n_chunk_idx is not None else None
                        if n_uid and n_uid not in seen_ids:
                            seen_ids.add(n_uid)
                            expanded_results.append({
                                "text": neighbor["text"],
                                "score": res["score"] * 0.9,  # понижаем вес соседей
                                "metadata": neighbor["metadata"],
                            })
            combined = expanded_results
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