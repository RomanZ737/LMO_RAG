"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
"""

import logging
from fastapi import APIRouter, Depends, HTTPException
from qdrant_client.grpc import FieldCondition, Filter
from qdrant_client.http.models import MatchAny, MatchValue
from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import QdrantClient

from app.clients.lmstudio_sdk_client import get_client
from app.core.config import settings
from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models import User
from app.services.chunk_storage import ChunkStorageService
from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.fulltext_search import FullTextSearchService

# ---- Импорты сервисов ----
from app.services.spell_check import correct_spelling_with_llm
from app.services.keyword_extractor import extract_keywords_and_phrases_llm, extract_phrases_fallback
from app.services.boosting import boost_exact_matches
from app.services.query_expansion import expand_query_with_glossary
from app.services.rrf import reciprocal_rank_fusion
from app.core.lang_utils import detect_language, extract_keywords
from app.services.fulltext_search import _fix_encoding

# ---- Схемы ----
from app.schemas.search import SearchQuery, SearchResponse, SearchResultItem

# ---- Логирование ----
from app.utils.logging_utils import pprint

router = APIRouter(prefix="/search", tags=["Search"])
logger = logging.getLogger(__name__)
lm_client = get_client()


@router.post("/", response_model=SearchResponse)
async def search(
    search_query: SearchQuery,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        # ========== ШАГ 1: Предобработка запроса ==========
        original_query = search_query.query
        query_lang = detect_language(original_query)
        pprint(f"🔍 Оригинальный запрос: {original_query}")

        # Начинаем сессию для лёгкой модели
        try:
            lm_client.begin_session(settings.SPELL_CHECK_MODEL, settings.LIGHT_MODEL_CONTEXT_LENGTH)
        except Exception as e:
            logger.error(f"Не удалось начать сессию: {e}")

        # Исправление опечаток
        if settings.ENABLE_SPELL_CHECK:
            original_query = correct_spelling_with_llm(original_query, lm_client)
            pprint(f"🔍 Исправленный запрос: {original_query}")

        # Извлечение ключевых слов и фраз
        if settings.ENABLE_LLM_KEYWORD_EXTRACTION:
            data = extract_keywords_and_phrases_llm(original_query, lm_client)
            keywords_ru = data.get("ru_keywords", [])
            keywords_en = data.get("en_keywords", [])
            phrases_ru = data.get("ru_phrases", [])
            phrases_en = data.get("en_phrases", [])
        else:
            keywords = extract_keywords(original_query, query_lang)
            keywords_ru = keywords if query_lang == 'ru' else []
            keywords_en = keywords if query_lang == 'en' else []
            phrases = extract_phrases_fallback(original_query, query_lang)
            phrases_ru = phrases if query_lang == 'ru' else []
            phrases_en = phrases if query_lang == 'en' else []

        # Расширение через глоссарий
        expanded_query = await expand_query_with_glossary(
            original_query, db,
            workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
            document_ids=search_query.document_ids,
            lm_client=lm_client,
        )

        pprint(f"🔍 Исходный запрос: {original_query}")
        if expanded_query != original_query:
            pprint(f"🔍 Расширенный запрос: {expanded_query}")

        # ========== ШАГ 2: Настройка параметров ==========
        top_k = search_query.top_k or settings.DEFAULT_SEARCH_TOP_K
        search_limit = top_k * settings.SEARCH_LIMIT_MULTIPLIER
        pprint(f"🔍 Параметры: top_k={top_k}, search_limit={search_limit}")

        # ========== ШАГ 3: Семантический поиск ==========
        semantic_results = []
        if search_query.search_type in ("semantic", "hybrid"):
            embedder = BGEM3EmbeddingService()
            query_vector = embedder.embed_text(expanded_query)

            client = QdrantClient(
                host=settings.QDRANT_HOST,
                port=settings.QDRANT_PORT,
                timeout=settings.QDRANT_TIMEOUT,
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
                limit=search_limit,
                offset=search_query.offset,
                query_filter=filter_condition,
                with_payload=True,
            )

            for point in search_result.points:
                semantic_results.append(({"payload": point.payload}, point.score))

        # ========== ШАГ 4: Полнотекстовый поиск ==========
        fulltext_results = []
        if search_query.search_type in ("fulltext", "hybrid"):
            fts = FullTextSearchService(db)
            items, total = await fts.search(
                query=expanded_query,
                workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
                document_type=search_query.document_type,
                document_ids=search_query.document_ids,
                limit=search_limit,
                offset=search_query.offset,
            )
            fulltext_results = [(item, item.get("score", 0)) for item in items]

        # ========== ШАГ 5: RRF ==========
        combined = reciprocal_rank_fusion(
            semantic_results,
            fulltext_results,
            k=settings.RRF_K,
            top_k=search_limit,
            text_weight=settings.RRF_TEXT_WEIGHT,
            vector_weight=settings.RRF_VECTOR_WEIGHT,
        )
        pprint(f"🔍 После RRF: {len(combined)} чанков")

        # ========== ШАГ 6: Бустинг ==========
        if getattr(settings, 'ENABLE_BOOSTING', True):
            combined = boost_exact_matches(
                combined,
                original_query,
                query_lang,
                {"ru": keywords_ru, "en": keywords_en},
                {"ru": phrases_ru, "en": phrases_en},
            )
            pprint(f"🔍 После бустинга")
        else:
            pprint("ℹ️ Бустинг отключён")

        # ========== ШАГ 7: Соседние чанки ==========
        if search_query.search_type != "fulltext" and combined:
            chunk_storage = ChunkStorageService(db)
            expanded_results = []
            seen_ids = set()
            window = settings.NEIGHBOR_WINDOW
            pprint(f"🔄 Добавление соседних чанков (window={window})...")

            for res in combined:
                meta = res.get("metadata", {})
                doc_id = meta.get("document_id")
                rev_id = meta.get("revision_id")
                chunk_idx = meta.get("chunk_index")
                uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else None
                if uid:
                    seen_ids.add(uid)
                expanded_results.append(res)

            neighbor_count = 0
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
                                "score": res["score"] * settings.NEIGHBOR_SCORE_MULTIPLIER,
                                "metadata": neighbor["metadata"],
                            })
                            neighbor_count += 1
            combined = expanded_results
            pprint(f"🔍 Добавлено {neighbor_count} соседних чанков, всего {len(combined)}")

        # ========== ШАГ 8: Ограничение ==========
        combined = combined[:top_k]
        total = len(combined)

        # ========== ШАГ 9: Формирование ответа ==========
        items = [SearchResultItem(text=_fix_encoding(res["text"]), score=res["score"], metadata=res["metadata"]) for res in combined]
        pprint(f"✅ Найдено {total} результатов")
        return SearchResponse(total=total, results=items)

    except Exception as e:
        logger.exception("Ошибка в поиске")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        lm_client.end_session(settings.SPELL_CHECK_MODEL)
        lm_client.unload_model(settings.AGGREGATION_MODEL)