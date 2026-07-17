"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
Поддерживает фильтрацию по нескольким workspace, типам документов и конкретным документам.

Улучшения (март 2026):
- Динамическое расширение запроса через глоссарий документов.
- Пост-фильтрация по ключевым словам (с использованием pymorphy2 для лемматизации).
- Настройка весов RRF через конфиг.
- Фильтрация соседних чанков по ключевым словам.
- Универсальный подход, не зависящий от конкретного запроса.
"""

import re
import asyncio
from typing import Optional, List, Set, Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue, MatchAny
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.fulltext_search import FullTextSearchService
from app.services.chunk_storage import ChunkStorageService
from app.core.config import settings
from app.api.deps import get_current_user
from app.db.models import User, DocumentRevision, Document
from app.db.session import get_db


def pprint(*args):
    print(*args, flush=True)

# ===== Инициализация pymorphy3 (или pymorphy2 как fallback) =====
try:
    import pymorphy3 as pymorphy
    morph = pymorphy.MorphAnalyzer()
    HAS_PYMORPHY = True
    print("✅ pymorphy3 загружен, лемматизация включена")
except ImportError:
    # fallback на pymorphy2 (только если pymorphy3 недоступен)
    try:
        import pymorphy2 as pymorphy
        # pymorphy2 может выдать ошибку при инициализации в Python 3.12
        morph = pymorphy.MorphAnalyzer()
        HAS_PYMORPHY = True
        print("✅ pymorphy2 загружен, лемматизация включена")
    except (ImportError, AttributeError, TypeError) as e:
        morph = None
        HAS_PYMORPHY = False
        print(f"⚠️ pymorphy не доступен: {e}. Лемматизация отключена.")
except (AttributeError, TypeError) as e:
    # Если pymorphy3 найден, но его инициализация упала (редко)
    morph = None
    HAS_PYMORPHY = False
    print(f"⚠️ Ошибка инициализации pymorphy3: {e}. Лемматизация отключена.")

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


# ------------------ Стоп-слова (русский + английский) ------------------
STOP_WORDS = {
    "ru": {
        "а", "без", "более", "бы", "был", "была", "были", "было", "в", "вам", "вас",
        "весь", "во", "вот", "все", "всего", "всех", "вы", "где", "да", "для", "до",
        "его", "ее", "ей", "ему", "если", "есть", "еще", "же", "за", "из", "или",
        "им", "их", "к", "как", "ко", "когда", "кто", "ли", "либо", "мне", "может",
        "мы", "на", "над", "нас", "не", "него", "нее", "нем", "них", "но", "о",
        "об", "один", "она", "они", "оно", "от", "по", "под", "при", "про", "с",
        "сам", "сво", "себе", "себя", "сейчас", "со", "так", "такое", "там", "то",
        "того", "тоже", "той", "только", "том", "тот", "ты", "у", "уж", "уже",
        "чего", "чем", "что", "чтобы", "эта", "эти", "это", "этого", "этой", "этом",
        "этот", "эту", "я", "является", "года", "лет", "числе"
    },
    "en": {
        "a", "an", "the", "at", "on", "in", "of", "to", "for", "with", "without",
        "by", "from", "up", "down", "off", "over", "under", "through", "between",
        "among", "into", "during", "within", "upon", "toward", "than", "so", "both",
        "each", "few", "more", "most", "other", "some", "such", "no", "nor", "not",
        "only", "own", "same", "then", "there", "when", "where", "while", "why",
        "will", "would", "could", "should", "might", "must"
    }
}

# Объединяем для быстрого поиска
STOP_WORDS_SET = STOP_WORDS["ru"] | STOP_WORDS["en"]


# ------------------ Функции для работы с запросом (универсальные) ------------------
def _extract_keywords(query: str) -> List[str]:
    """
    Извлекает значимые слова из запроса (без стоп-слов и коротких слов).
    Если доступен pymorphy2, приводит слова к нормальной форме (лемме).
    """
    # Удаляем пунктуацию, приводим к нижнему регистру
    words = re.findall(r'\b[а-яa-z]{2,}\b', query.lower())

    keywords = []
    for word in words:
        if len(word) < 3:
            continue
        if word in STOP_WORDS_SET:
            continue
        # Лемматизация (если доступна)
        if HAS_PYMORPHY and morph:
            parsed = morph.parse(word)[0]
            lemma = parsed.normal_form
            # Если лемма не является стоп-словом, используем её
            if lemma not in STOP_WORDS_SET:
                keywords.append(lemma)
                continue
        # Если лемматизация не используется или слово вышло стоп-словом, оставляем оригинал
        keywords.append(word)

    # Уникальные
    return list(set(keywords))


async def _expand_query_with_glossary(
    query: str,
    db: AsyncSession,
    workspace_ids: Optional[List[int]] = None,
    document_ids: Optional[List[int]] = None,
) -> str:
    """
    Загружает глоссарии из документов (поле glossary в DocumentRevision),
    находит определения для терминов из запроса и возвращает расширенный запрос.
    """
    if not settings.ENABLE_QUERY_EXPANSION:
        return query

    # 1. Получаем все ревизии для заданных документов/воркспейсов
    stmt = select(DocumentRevision).join(Document)
    conditions = []
    if workspace_ids:
        conditions.append(Document.workspace_id.in_(workspace_ids))
    if document_ids:
        conditions.append(Document.id.in_(document_ids))
    if conditions:
        stmt = stmt.where(*conditions)

    result = await db.execute(stmt)
    revisions = result.scalars().all()

    # 2. Собираем глоссарий (объединяем все определения)
    glossary: Dict[str, str] = {}
    for rev in revisions:
        if rev.glossary and isinstance(rev.glossary, dict):
            glossary.update(rev.glossary)

    if not glossary:
        return query  # нет глоссария

    # 3. Извлекаем ключевые слова из запроса
    keywords = _extract_keywords(query)
    if not keywords:
        return query

    # 4. Находим определения для этих ключевых слов
    expansions = []
    for kw in keywords:
        # Точное совпадение
        if kw in glossary:
            expansions.append(glossary[kw])
        # Частичное совпадение (например, "впп" найдёт "ВПП")
        for term, definition in glossary.items():
            term_lower = term.lower()
            if kw in term_lower or term_lower in kw:
                expansions.append(definition)

    # 5. Добавляем уникальные определения к запросу
    if expansions:
        # Берём не более 5 уникальных определений, чтобы не перегружать
        unique_expansions = list(set(expansions))[:5]
        expanded = query + " " + " ".join(unique_expansions)
        return expanded

    return query


def _filter_by_keywords(items: List[dict], keywords: List[str]) -> List[dict]:
    """
    Оставляет только те чанки, в которых встречается хотя бы одно ключевое слово.
    """
    if not keywords or not settings.ENABLE_POST_FILTERING:
        return items

    filtered = []
    for item in items:
        text = item.get("text", "").lower()
        # Проверяем наличие любого ключевого слова (с учётом лемм)
        found = False
        for kw in keywords:
            if kw in text:
                found = True
                break
        if found:
            filtered.append(item)
    return filtered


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


# ------------------ RRF (Reciprocal Rank Fusion) ------------------
def reciprocal_rank_fusion(
    semantic_results: List[tuple],
    fulltext_results: List[tuple],
    k: int = 60,
    top_k: int = 10,
    text_weight: float = None,
    vector_weight: float = None,
) -> List[dict]:
    """
    Объединяет результаты через RRF с весами.
    Веса берутся из настроек, если не переданы явно.
    """
    if text_weight is None:
        text_weight = settings.RRF_TEXT_WEIGHT
    if vector_weight is None:
        vector_weight = settings.RRF_VECTOR_WEIGHT

    scores = {}
    # Собираем все результаты в словарь с ключами для дедупликации
    for rank, (item, score) in enumerate(semantic_results, start=1):
        payload = item.get("payload", {})
        doc_id = payload.get("document_id")
        rev_id = payload.get("revision_id")
        chunk_idx = payload.get("chunk_index")
        uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else f"semantic_{rank}"
        if uid not in scores:
            scores[uid] = 0.0
        scores[uid] += vector_weight / (k + rank)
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
                    "score": scores[uid],
                    "metadata": payload
                })
            else:
                results.append({
                    "text": _fix_encoding(item.get("text", "")),
                    "score": scores[uid],
                    "metadata": item.get("metadata", {})
                })
    return results


# ------------------ Основной эндпоинт поиска ------------------
@router.post("/", response_model=SearchResponse)
async def search(
    search_query: SearchQuery,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Гибридный поиск с поддержкой расширения запроса, пост-фильтрации и RRF.
    """
    try:
        # ========== ШАГ 1: Предобработка запроса ==========
        original_query = search_query.query
        keywords = _extract_keywords(original_query)  # для фильтрации и глоссария

        # Расширяем запрос через глоссарий (если включено)
        expanded_query = await _expand_query_with_glossary(
            query=original_query,
            db=db,
            workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
            document_ids=search_query.document_ids,
        )

        # Логируем
        print(f"🔍 Исходный запрос: {original_query}")
        if expanded_query != original_query:
            print(f"🔍 Расширенный запрос: {expanded_query}")
        print(f"🔍 Ключевые слова: {keywords}")

        # ========== ШАГ 2: Настройка параметров поиска ==========
        limit_multiplier = 2  # чтобы после фильтрации осталось достаточно
        top_k = search_query.top_k if search_query.top_k else settings.DEFAULT_SEARCH_TOP_K
        search_limit = top_k * limit_multiplier

        # ========== ШАГ 3: Семантический поиск (Qdrant) ==========
        semantic_results = []
        if search_query.search_type in ("semantic", "hybrid"):
            embedder = BGEM3EmbeddingService()
            query_vector = embedder.embed_text(expanded_query)  # используем расширенный запрос

            client = QdrantClient(
                host=settings.QDRANT_HOST,
                port=settings.QDRANT_PORT,
            )

            # Строим фильтр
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

            # Выполняем запрос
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

        # ========== ШАГ 4: Полнотекстовый поиск (PostgreSQL) ==========
        fulltext_results = []
        if search_query.search_type in ("fulltext", "hybrid"):
            fts = FullTextSearchService(db)
            items, total = await fts.search(
                query=expanded_query,  # используем расширенный запрос
                workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
                document_type=search_query.document_type,
                document_ids=search_query.document_ids,
                limit=search_limit,
                offset=search_query.offset,
            )
            fulltext_results = [(item, item.get("score", 0)) for item in items]

        # ========== ШАГ 5: Объединение результатов (RRF) ==========
        if search_query.search_type == "semantic":
            combined = []
            for item, score in semantic_results:
                payload = item.get("payload", {})
                combined.append({
                    "text": _fix_encoding(payload.get("text", "")),
                    "score": score,
                    "metadata": payload,
                })
        elif search_query.search_type == "fulltext":
            combined = []
            for item, _ in fulltext_results:
                combined.append({
                    "text": _fix_encoding(item.get("text", "")),
                    "score": item.get("score", 0),
                    "metadata": item.get("metadata", {}),
                })
        else:  # hybrid
            combined = reciprocal_rank_fusion(
                semantic_results,
                fulltext_results,
                k=settings.RRF_K,
                top_k=search_limit,  # временно берём больше, чтобы после фильтрации осталось достаточно
                text_weight=settings.RRF_TEXT_WEIGHT,
                vector_weight=settings.RRF_VECTOR_WEIGHT,
            )

        # ========== ШАГ 6: Пост-фильтрация по ключевым словам ==========
        if keywords and settings.ENABLE_POST_FILTERING:
            combined = _filter_by_keywords(combined, keywords)
            print(f"🔍 После фильтрации осталось {len(combined)} чанков")

        # ========== ШАГ 7: Фильтрация по score (порог) ==========
        threshold = settings.SEARCH_SCORE_THRESHOLD
        if threshold > 0:
            combined = [res for res in combined if res["score"] >= threshold]

        # ========== ШАГ 8: Добавление соседних чанков (контекст) ==========
        if search_query.search_type != "fulltext" and combined:
            chunk_storage = ChunkStorageService(db)
            expanded_results = []
            seen_ids = set()
            window = settings.NEIGHBOR_WINDOW

            # 8.1. Добавляем основные результаты
            for res in combined:
                meta = res.get("metadata", {})
                doc_id = meta.get("document_id")
                rev_id = meta.get("revision_id")
                chunk_idx = meta.get("chunk_index")
                uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else None
                if uid:
                    seen_ids.add(uid)
                expanded_results.append(res)

            # 8.2. Добавляем соседей, но только если они содержат ключевые слова
            for idx, res in enumerate(combined):
                try:
                    meta = res.get("metadata", {})
                    doc_id = meta.get("document_id")
                    rev_id = meta.get("revision_id")
                    chunk_idx = meta.get("chunk_index")
                    if doc_id and rev_id and chunk_idx is not None:
                        pprint(f"🔄 Получение соседей для документа {doc_id}, ревизии {rev_id}, чанка {chunk_idx}")
                        neighbors = await chunk_storage.get_neighbor_chunks(
                            document_id=doc_id,
                            revision_id=rev_id,
                            chunk_index=chunk_idx,
                            window=window,
                        )
                        pprint(f"   Найдено {len(neighbors)} соседей")
                        for neighbor in neighbors:
                            # Проверяем, содержит ли сосед ключевые слова (если есть)
                            if keywords and settings.NEIGHBOR_FILTER_ENABLED:
                                neighbor_text = neighbor.get("text", "").lower()
                                if not any(kw in neighbor_text for kw in keywords):
                                    continue  # пропускаем нерелевантного соседа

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
                except Exception as e:
                    pprint(f"❌ Ошибка при обработке соседей для чанка {idx}: {e}")
                    import traceback
                    traceback.print_exc()
                    # Пропускаем этот чанк и продолжаем
                    continue

            combined = expanded_results

        # ========== ШАГ 9: Ограничиваем количество (top_k) ==========
        combined = combined[:top_k]
        total = len(combined)

        # ========== ШАГ 10: Формирование ответа ==========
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