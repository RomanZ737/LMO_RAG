"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
Поддерживает фильтрацию по нескольким workspace, типам документов и конкретным документам.

Улучшения (апрель 2026):
- Динамическое расширение запроса через глоссарий документов.
- Пост-фильтрация по ключевым словам (с использованием pymorphy3 для лемматизации).
- Настройка весов RRF через конфиг.
- Фильтрация соседних чанков по ключевым словам.
- Универсальный подход, не зависящий от конкретного запроса.
- Исправление опечаток (pyspellchecker).
- Выделение ключевых фраз (n-граммы) и усиленный бустинг точных совпадений.
- Детальное логирование для анализа результатов.
- Увеличен `limit_multiplier` (с 5 до 7) для захвата большего числа низкоранговых чанков.
- Расширен список стоп-слов (добавлены формы "какой").
"""

import re
import logging
from typing import Optional, List, Set, Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue, MatchAny
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from spellchecker import SpellChecker
import pymorphy3

from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.fulltext_search import FullTextSearchService
from app.services.chunk_storage import ChunkStorageService
from app.core.config import settings
from app.api.deps import get_current_user
from app.db.models import User, DocumentRevision, Document
from app.db.session import get_db

# ===== Инициализация =====
morph = pymorphy3.MorphAnalyzer()
HAS_PYMORPHY = True
print("✅ pymorphy3 загружен, лемматизация включена")

spell_ru = SpellChecker(language='ru')
spell_en = SpellChecker(language='en')
HAS_SPELLCHECKER = True
print("✅ pyspellchecker загружен, исправление опечаток включено")

router = APIRouter(prefix="/search", tags=["Search"])

# ------------------ Логирование ------------------
logger = logging.getLogger(__name__)

def pprint(*args):
    print(*args, flush=True)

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
# Расширенный список стоп-слов (добавлены формы "какой")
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
        "этот", "эту", "я", "является", "года", "лет", "числе",
        # Добавленные формы "какой"
        "какой", "какая", "какое", "какие", "каких", "каком", "какому", "какой-то"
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
STOP_WORDS_SET = STOP_WORDS["ru"] | STOP_WORDS["en"]

# ------------------ Исправление опечаток ------------------
def _correct_spelling(query: str) -> str:
    words = query.split()
    corrected = []
    for word in words:
        clean = re.sub(r'[^\w\s]', '', word)
        if len(clean) < 3 or clean.lower() in STOP_WORDS_SET:
            corrected.append(word)
            continue
        if spell_ru.known([clean]) or spell_en.known([clean]):
            corrected.append(word)
            continue
        candidates_ru = spell_ru.candidates(clean)
        candidates_en = spell_en.candidates(clean)
        if candidates_ru:
            corrected.append(spell_ru.correction(clean))
        elif candidates_en:
            corrected.append(spell_en.correction(clean))
        else:
            corrected.append(word)
    return " ".join(corrected)

# ------------------ Функции для работы с запросом ------------------
def _extract_keywords(query: str) -> List[str]:
    words = re.findall(r'\b[а-яa-z]{2,}\b', query.lower())
    keywords = []
    for word in words:
        if len(word) < 3 or word in STOP_WORDS_SET:
            continue
        if HAS_PYMORPHY and morph:
            parsed = morph.parse(word)[0]
            lemma = parsed.normal_form
            if lemma not in STOP_WORDS_SET:
                keywords.append(lemma)
                continue
        keywords.append(word)
    return list(set(keywords))

def _extract_phrases(query: str, max_ngram: int = 3) -> List[str]:
    words = re.findall(r'\b[а-яa-z]+\b', query.lower())
    phrases = []
    for n in range(2, max_ngram+1):
        for i in range(len(words)-n+1):
            phrase = " ".join(words[i:i+n])
            if not all(w in STOP_WORDS_SET for w in words[i:i+n]):
                phrases.append(phrase)
    return list(set(phrases))

def _boost_exact_matches(items: List[dict], query: str) -> List[dict]:
    """
    Усиленный бустинг точных совпадений.
    - За каждую найденную фразу (n-грамму) добавляется бонус 0.1.
    - Если найдена полная фраза (все ключевые слова запроса в любом порядке), добавляется бонус 0.5.
    """
    phrases = _extract_phrases(query)
    keywords = _extract_keywords(query)
    # Полная фраза из ключевых слов (порядок не важен, проверяем наличие всех)
    full_phrase_terms = " ".join(keywords)  # просто строка для проверки, но нужно проверять наличие каждого слова

    for item in items:
        text = item.get("text", "").lower()
        boost = 0.0

        # Бустинг за наличие любых n-грамм
        for phrase in phrases:
            if phrase in text:
                boost += 0.1
        # Дополнительный бонус, если все ключевые слова присутствуют
        if keywords:
            all_present = all(kw in text for kw in keywords)
            if all_present:
                boost += 0.5

        if boost > 0:
            item["score"] = item["score"] * (1 + boost)
            item["score"] = min(item["score"], 1.0)
    return items

async def _expand_query_with_glossary(
    query: str,
    db: AsyncSession,
    workspace_ids: Optional[List[int]] = None,
    document_ids: Optional[List[int]] = None,
) -> str:
    if not settings.ENABLE_QUERY_EXPANSION:
        return query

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

    glossary: Dict[str, str] = {}
    for rev in revisions:
        if rev.glossary and isinstance(rev.glossary, dict):
            glossary.update(rev.glossary)

    if not glossary:
        pprint("ℹ️ Глоссарий не найден для выбранных документов")
        return query

    keywords = _extract_keywords(query)
    if not keywords:
        pprint("ℹ️ Нет ключевых слов для поиска в глоссарии")
        return query

    pprint(f"🔍 Поиск в глоссарии для терминов: {keywords}")

    expansions = []
    for kw in keywords:
        found = False
        for term, definition in glossary.items():
            term_lower = term.lower()
            if kw in term_lower or term_lower in kw:
                expansions.append(definition)
                found = True
                pprint(f"   ✅ Найдено определение для '{kw}': '{term}' → {definition[:50]}...")
        if not found:
            pprint(f"   ❌ Не найдено определение для '{kw}'")

    if expansions:
        unique_expansions = list(set(expansions))[:5]
        expanded = query + " " + " ".join(unique_expansions)
        pprint(f"🔍 Расширенный запрос: {expanded}")
        return expanded

    pprint("ℹ️ Расширение запроса не дало результатов (нет совпадений в глоссарии)")
    return query

def _filter_by_keywords(items: List[dict], keywords: List[str]) -> List[dict]:
    if not keywords or not settings.ENABLE_POST_FILTERING:
        return items
    filtered = []
    for item in items:
        text = item.get("text", "").lower()
        if any(kw in text for kw in keywords):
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
    search_type: str = "hybrid"

class SearchResultItem(BaseModel):
    text: str
    score: float
    metadata: dict

class SearchResponse(BaseModel):
    total: int
    results: List[SearchResultItem]

# ------------------ RRF ------------------
def reciprocal_rank_fusion(
    semantic_results: List[tuple],
    fulltext_results: List[tuple],
    k: int = 60,
    top_k: int = 10,
    text_weight: float = None,
    vector_weight: float = None,
) -> List[dict]:
    if text_weight is None:
        text_weight = settings.RRF_TEXT_WEIGHT
    if vector_weight is None:
        vector_weight = settings.RRF_VECTOR_WEIGHT

    scores = {}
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

    sorted_uids = sorted([uid for uid in scores if not uid.startswith("data_")], key=lambda x: scores[x], reverse=True)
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

# ------------------ Основной эндпоинт ------------------
@router.post("/", response_model=SearchResponse)
async def search(
    search_query: SearchQuery,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        # ========== ШАГ 1: Предобработка запроса ==========
        original_query = search_query.query

        if settings.ENABLE_SPELL_CHECK:
            corrected_query = _correct_spelling(original_query)
            if corrected_query != original_query:
                pprint(f"🔍 Исправленный запрос: {corrected_query}")
            original_query = corrected_query

        keywords = _extract_keywords(original_query)
        phrases = _extract_phrases(original_query)

        expanded_query = await _expand_query_with_glossary(
            query=original_query,
            db=db,
            workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
            document_ids=search_query.document_ids,
        )

        pprint(f"🔍 Исходный запрос: {original_query}")
        if expanded_query != original_query:
            pprint(f"🔍 Расширенный запрос: {expanded_query}")
        pprint(f"🔍 Ключевые слова: {keywords}")
        pprint(f"🔍 Фразы для бустинга: {phrases}")

        # ========== ШАГ 2: Настройка параметров ==========
        # Увеличиваем лимит до 7, чтобы гарантировать попадание низкоранговых чанков
        limit_multiplier = 7
        top_k = search_query.top_k if search_query.top_k else settings.DEFAULT_SEARCH_TOP_K
        search_limit = top_k * limit_multiplier
        pprint(f"🔍 Параметры: top_k={top_k}, search_limit={search_limit}, RRF_TEXT_WEIGHT={settings.RRF_TEXT_WEIGHT}")

        # ========== ШАГ 3: Семантический поиск ==========
        semantic_results = []
        if search_query.search_type in ("semantic", "hybrid"):
            embedder = BGEM3EmbeddingService()
            query_vector = embedder.embed_text(expanded_query)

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
        else:
            combined = reciprocal_rank_fusion(
                semantic_results,
                fulltext_results,
                k=settings.RRF_K,
                top_k=search_limit,
                text_weight=settings.RRF_TEXT_WEIGHT,
                vector_weight=settings.RRF_VECTOR_WEIGHT,
            )
            pprint(f"🔍 После RRF: {len(combined)} чанков")
            # Логируем первые 5 чанков для отладки
            for i, c in enumerate(combined[:5]):
                pprint(f"   [{i+1}] score={c['score']:.4f}, text: {c['text'][:100]}...")

        # ========== ШАГ 6: Пост-фильтрация ==========
        if keywords and settings.ENABLE_POST_FILTERING:
            combined = _filter_by_keywords(combined, keywords)
            pprint(f"🔍 После фильтрации осталось {len(combined)} чанков")

        # ========== ШАГ 7: Бустинг точных совпадений ==========
        if phrases or keywords:
            combined = _boost_exact_matches(combined, original_query)
            pprint(f"🔍 После бустинга точных совпадений (фраз: {len(phrases)}, ключевых слов: {len(keywords)})")

        # ========== ШАГ 8: Порог score ==========
        threshold = settings.SEARCH_SCORE_THRESHOLD
        if threshold > 0:
            combined = [res for res in combined if res["score"] >= threshold]

        # ========== ШАГ 9: Соседние чанки ==========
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
                        if keywords and settings.NEIGHBOR_FILTER_ENABLED:
                            neighbor_text = neighbor.get("text", "").lower()
                            if not any(kw in neighbor_text for kw in keywords):
                                continue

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

        # ========== ШАГ 10: Ограничение ==========
        combined = combined[:top_k]
        total = len(combined)

        # ========== ШАГ 11: Формирование ответа ==========
        items = [
            SearchResultItem(
                text=res["text"],
                score=res["score"],
                metadata=res["metadata"],
            )
            for res in combined
        ]

        pprint(f"✅ Найдено {total} результатов (после всех фильтров)")

        return SearchResponse(
            total=total,
            results=items
        )

    except Exception as e:
        logger.exception("Ошибка в поиске")
        raise HTTPException(status_code=500, detail=str(e))