"""
Search routes.

Гибридный поиск: семантический (Qdrant) + полнотекстовый (PostgreSQL).
Поддерживает фильтрацию по нескольким workspace, типам документов и конкретным документам.

Мультиязычная адаптация (май 2026):
- Использование lang_utils для детекции языка.
- Исправление опечаток через LLM.
- Извлечение ключевых слов и фраз для бустинга через LLM.
- Пост-фильтрация с обязательным наличием фокусного слова.
- Поддержка кросс-языкового полнотекстового поиска через fulltext_search.py.
"""

import hashlib
import time
import re
import json
import logging
from typing import Optional, List, Set, Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchValue, MatchAny
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.services.chunk_filter import filter_chunks_with_llm
from app.services.llm.aggregation import AggregationService
from app.clients.lmstudio_sdk_client import get_client
from app.core.lang_utils import (
    detect_language,
    extract_keywords,
    translate_query,
    STOP_WORDS_RU,
    STOP_WORDS_EN,
)
from app.services.embeddings.bge_m3_service import BGEM3EmbeddingService
from app.services.fulltext_search import FullTextSearchService
from app.services.chunk_storage import ChunkStorageService
from app.core.config import settings
from app.api.deps import get_current_user
from app.db.models import User, DocumentRevision, Document
from app.db.session import get_db

# Создаём один экземпляр клиента на всё приложение
lm_client = get_client()

# Кэш для исправленных запросов
_spell_cache = {}  # {hash: (timestamp, corrected_query)}
# Кэш для ключевых слов и фраз, извлечённых через LLM
_keyword_phrase_cache = {}  # {hash: (timestamp, {"ru_keywords": [...], "en_keywords": [...], "ru_phrases": [...], "en_phrases": [...]})}
# Стоп-слова для fallback (не используются, если включена LLM)
STOP_WORDS_SET = STOP_WORDS_RU | STOP_WORDS_EN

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

# ------------------ Исправление опечаток через LLM ------------------
def _correct_spelling_with_llm(query: str) -> str:
    """
    Исправляет опечатки в запросе с помощью LLM.
    Возвращает исправленный запрос или исходный при ошибке.
    """
    if not settings.ENABLE_LLM_SPELL_CHECK:
        logger.debug("Исправление опечаток через LLM отключено в настройках")
        return query

    # Кэширование
    cache_key = hashlib.md5(query.encode('utf-8')).hexdigest()
    if cache_key in _spell_cache:
        ts, cached = _spell_cache[cache_key]
        if time.time() - ts < settings.SPELL_CHECK_CACHE_TTL:
            logger.info(f"Исправление опечаток взято из кэша: '{query}' -> '{cached}'")
            return cached

    prompt = (
        "Ты — профессиональный авиационный ассистент. Исправь только явные орфографические ошибки в запросе пользователя. "
        "НЕ ЗАМЕНЯЙ авиационные термины на синонимы. Например, 'закрылки' нельзя заменять на 'закрывающие дюймы'. "
        "Сохрани все английские термины в оригинале (например, trailing flaps, alternate flap extension system). "
        "Верни только исправленный текст без дополнительных комментариев."
        f"\n\nЗапрос: {query}"
    )

    try:
        logger.info(f"Отправка запроса на исправление опечаток в LLM: '{query}'")
        response = lm_client.chat_complete(
            messages=[{"role": "user", "content": prompt}],
            model=settings.SPELL_CHECK_MODEL,
            temperature=settings.SPELL_CHECK_TEMPERATURE,
            max_tokens=settings.SPELL_CHECK_MAX_TOKENS,
            context_length=settings.SPELL_CHECK_CONTEXT_LENGTH,
            reload_if_context_mismatch=False,
        )
        corrected = response.strip()
        if not corrected or corrected.lower() == query.lower():
            logger.info(f"Исправление опечаток не изменило запрос: '{query}'")
            corrected = query
        else:
            logger.info(f"Исправление опечаток: '{query}' -> '{corrected}'")
        _spell_cache[cache_key] = (time.time(), corrected)
        return corrected
    except Exception as e:
        logger.exception(f"Ошибка при исправлении опечаток через LLM: {e}")
        return query  # fallback

# ------------------ Извлечение ключевых слов и фраз через LLM ------------------
def _extract_keywords_and_phrases_llm(query: str) -> Dict[str, List[str]]:
    """
    Извлекает ключевые слова и фразы для бустинга на русском и английском через LLM.
    Возвращает словарь с ключами:
      - ru_keywords
      - en_keywords
      - ru_phrases
      - en_phrases
    Если LLM отключена или произошла ошибка, возвращает пустые списки.
    """
    if not settings.ENABLE_LLM_KEYWORD_EXTRACTION:
        logger.debug("Извлечение ключевых слов и фраз через LLM отключено в настройках")
        return {"ru_keywords": [], "en_keywords": [], "ru_phrases": [], "en_phrases": []}

    # Кэширование
    cache_key = hashlib.md5(query.encode('utf-8')).hexdigest()
    if cache_key in _keyword_phrase_cache:
        ts, cached = _keyword_phrase_cache[cache_key]
        if time.time() - ts < settings.KEYWORD_EXTRACTION_CACHE_TTL:
            logger.info(f"Ключевые слова и фразы взяты из кэша: {cached}")
            return cached

    prompt = (
        "Ты — помощник по авиационной документации. Извлеки из запроса пользователя:\n"
        "1. Ключевые слова (отдельные термины, сущности) на русском и английском. Дай 2–3 ключевых слова, которые точно отражают суть запроса. "
        "Избегай обобщённых синонимов, если они не являются прямыми эквивалентами (например, для 'сезонная подготовка' не используй 'дополнительные тренировки').\n"
        "2. Словосочетания (фразы из 2–4 слов) на русском и английском, которые наиболее точно отражают суть запроса и могут встречаться в авиационной документации как устойчивые выражения. "
        "Фразы должны быть дословными формулировками, реально используемыми в документах (например, 'проведение сезонной подготовки', 'контроль выполнения SOP').\n"
        "**Важно:** русские слова и фразы должны быть только на русском языке, английские — только на английском. Не смешивай языки в одном списке.\n"
        "Верни только JSON с полями: ru_keywords, en_keywords, ru_phrases, en_phrases.\n"
        "Пример для запроса 'Обязанности пилота-инструктора':\n"
        "{\n"
        "  \"ru_keywords\": [\"пилот-инструктор\", \"обязанности\"],\n"
        "  \"en_keywords\": [\"pilot instructor\", \"duties\"],\n"
        "  \"ru_phrases\": [\"обязанности пилота-инструктора\", \"выполнение функций инструктора\"],\n"
        "  \"en_phrases\": [\"duties of pilot instructor\", \"instructor responsibilities\"]\n"
        "}\n"
        f"\nЗапрос: {query}"
    )

    try:
        logger.info(f"Отправка запроса на извлечение ключевых слов и фраз в LLM: '{query}'")
        response = lm_client.chat_complete(
            messages=[{"role": "user", "content": prompt}],
            model=settings.KEYWORD_EXTRACTION_MODEL,
            temperature=settings.KEYWORD_EXTRACTION_TEMPERATURE,
            max_tokens=settings.KEYWORD_EXTRACTION_MAX_TOKENS,
            context_length=settings.KEYWORD_EXTRACTION_CONTEXT_LENGTH,
            reload_if_context_mismatch=False,
        )
        # Парсим JSON-ответ
        data = json.loads(response.strip())
        result = {
            "ru_keywords": data.get("ru_keywords", []),
            "en_keywords": data.get("en_keywords", []),
            "ru_phrases": data.get("ru_phrases", []),
            "en_phrases": data.get("en_phrases", []),
        }
        _keyword_phrase_cache[cache_key] = (time.time(), result)
        logger.info(f"Извлечены ключевые слова и фразы: {result}")
        return result
    except json.JSONDecodeError as e:
        logger.exception(f"Ошибка парсинга JSON при извлечении ключевых слов и фраз: {e}. Ответ: {response[:200]}")
        return {"ru_keywords": [], "en_keywords": [], "ru_phrases": [], "en_phrases": []}
    except Exception as e:
        logger.exception(f"Ошибка при извлечении ключевых слов и фраз через LLM: {e}")
        return {"ru_keywords": [], "en_keywords": [], "ru_phrases": [], "en_phrases": []}

# ------------------ Fallback функции (используются если LLM отключена) ------------------
def _extract_phrases_fallback(query: str, lang: str, max_ngram: int = 2) -> List[str]:
    """
    Упрощённый fallback для извлечения фраз, если LLM не доступна.
    Использует старую эвристику (лемматизация + биграммы с фокусным словом).
    """
    from app.core.lang_utils import find_focus_word, get_stop_words, is_abbreviation, lemmatize_text, morph
    if not query:
        return []

    lemmatized = lemmatize_text(query, lang)
    words = lemmatized.split()
    stop = get_stop_words(lang)
    significant = []
    for w in words:
        if w in stop or len(w) < 2:
            continue
        if is_abbreviation(w):
            significant.append(w)
            continue
        if lang == 'ru':
            parsed = morph.parse(w)[0]
            if parsed.tag.POS not in ('NOUN', 'ADJF', 'ADJS'):
                continue
            w = parsed.normal_form
        significant.append(w)

    # Разбиваем составные термины (содержат дефис)
    expanded = []
    for w in significant:
        if '-' in w:
            parts = w.split('-')
            expanded.extend(parts)
            expanded.append(w)
        else:
            expanded.append(w)
    significant = list(dict.fromkeys(expanded))
    if not significant:
        return []

    focus = find_focus_word(significant, lang)
    if not focus:
        focus = significant[0]

    phrases = []
    for n in range(2, max_ngram + 1):
        for i in range(len(significant) - n + 1):
            phrase = " ".join(significant[i:i+n])
            if focus in phrase:
                phrases.append(phrase)
    return list(dict.fromkeys(phrases))[:10]

# ------------------ Функция проверки релевантности с фокусным словом ------------------
def is_chunk_relevant_with_focus(
    chunk_text: str,
    keywords: List[str],
    focus_word: Optional[str] = None,
    threshold: float = 0.67
) -> bool:
    """
    Проверяет релевантность чанка с учётом фокусного слова.
    Если focus_word задан, требует его наличия И хотя бы одного другого ключевого слова.
    Иначе использует стандартную логику (порог).
    """
    if not keywords:
        return True

    text_lower = chunk_text.lower()
    found = sum(1 for kw in keywords if kw in text_lower)
    total = len(keywords)

    if focus_word:
        # Проверяем наличие фокусного слова
        has_focus = focus_word in text_lower
        if not has_focus:
            return False
        # Требуем хотя бы одно другое ключевое слово (если есть другие слова)
        other_keywords = [kw for kw in keywords if kw != focus_word]
        if not other_keywords:
            # Если других слов нет, то достаточно фокуса (но это редкий случай)
            return True
        has_other = any(kw in text_lower for kw in other_keywords)
        return has_other
    else:
        # Старая логика
        if total <= 2:
            return found == total
        required = max(2, int(total * threshold))
        return found >= required

# ------------------ Бустинг точных совпадений ------------------
def _boost_exact_matches(
    items: List[dict],
    query: str,
    lang: str,
    keywords_by_lang: Dict[str, List[str]] = None,
    phrases_by_lang: Dict[str, List[str]] = None,
) -> List[dict]:
    """
    Усиленный бустинг точных совпадений с учётом языка чанка.
    Использует ключевые слова и фразы, полученные от LLM (или fallback).
    """
    if keywords_by_lang is None:
        keywords_by_lang = {}
    if phrases_by_lang is None:
        phrases_by_lang = {}

    for item in items:
        chunk_lang = item.get("metadata", {}).get("language", "en")
        keywords = keywords_by_lang.get(chunk_lang, [])
        phrases = phrases_by_lang.get(chunk_lang, [])
        text = item.get("text", "").lower()
        boost = 0.0
        for phrase in phrases:
            if phrase in text:
                boost += 0.1
        if keywords:
            all_present = all(kw in text for kw in keywords)
            if all_present:
                boost += 0.5
        if boost > 0:
            item["score"] = item["score"] * (1 + boost)
            item["score"] = min(item["score"], 1.0)
    return items

# ------------------ Расширение запроса через глоссарий ------------------
async def _expand_query_with_glossary(
    query: str,
    db: AsyncSession,
    workspace_ids: Optional[List[int]] = None,
    document_ids: Optional[List[int]] = None,
) -> str:
    if not settings.ENABLE_QUERY_EXPANSION:
        return query

    query_lang = detect_language(query)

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

    glossaries_by_lang = {}
    for rev in revisions:
        if rev.glossary and isinstance(rev.glossary, dict):
            lang = getattr(rev, 'glossary_language', None)
            if not lang:
                sample = " ".join(list(rev.glossary.keys())[:3])
                lang = detect_language(sample) if sample else 'en'
            if lang not in glossaries_by_lang:
                glossaries_by_lang[lang] = {}
            glossaries_by_lang[lang].update(rev.glossary)

    if not glossaries_by_lang:
        pprint("ℹ️ Глоссарий не найден для выбранных документов")
        return query

    keywords = extract_keywords(query, query_lang)
    if not keywords:
        pprint("ℹ️ Нет ключевых слов для поиска в глоссарии")
        return query

    pprint(f"🔍 Поиск в глоссарии для терминов: {keywords} (язык запроса: {query_lang})")

    expansions = []
    for glossary_lang, glossary in glossaries_by_lang.items():
        if glossary_lang == query_lang:
            search_keywords = keywords
        else:
            translated_query = translate_query(query, glossary_lang, client=lm_client)
            if translated_query == query:
                continue
            search_keywords = extract_keywords(translated_query, glossary_lang)
            pprint(f"   Перевод терминов для глоссария ({glossary_lang}): {search_keywords}")

        for kw in search_keywords:
            found = False
            for term, definition in glossary.items():
                term_lower = term.lower()
                if kw in term_lower or term_lower in kw:
                    expansions.append(definition)
                    found = True
                    pprint(f"   ✅ Найдено определение для '{kw}' (язык глоссария: {glossary_lang}): '{term}' → {definition[:50]}...")
            if not found:
                pprint(f"   ❌ Не найдено определение для '{kw}' в глоссарии языка {glossary_lang}")

    if expansions:
        unique_expansions = list(set(expansions))[:5]
        expanded = query + " " + " ".join(unique_expansions)
        pprint(f"🔍 Расширенный запрос: {expanded}")
        return expanded

    pprint("ℹ️ Расширение запроса не дало результатов (нет совпадений в глоссарии)")
    return query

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
        query_lang = detect_language(original_query)
        pprint(f"🔍 Оригинальный запрос: {original_query}")

        # Начинаем сессию для лёгких LLM-задач
        try:
            lm_client.begin_session(settings.SPELL_CHECK_MODEL, settings.LIGHT_MODEL_CONTEXT_LENGTH)
        except Exception as e:
            logger.error(f"Не удалось начать сессию для модели {settings.SPELL_CHECK_MODEL}: {e}")

        if settings.ENABLE_SPELL_CHECK:
            corrected_query = _correct_spelling_with_llm(original_query)
            if corrected_query != original_query:
                pprint(f"🔍 Исправленный запрос: {corrected_query}")
            original_query = corrected_query

        # Извлечение ключевых слов и фраз через LLM (или fallback)
        if settings.ENABLE_LLM_KEYWORD_EXTRACTION:
            data = _extract_keywords_and_phrases_llm(original_query)
            keywords_ru = data.get("ru_keywords", [])
            keywords_en = data.get("en_keywords", [])
            phrases_ru = data.get("ru_phrases", [])
            phrases_en = data.get("en_phrases", [])
            pprint(f"🔍 Ключевые слова (LLM): RU={keywords_ru}, EN={keywords_en}")
            pprint(f"🔍 Фразы для бустинга (LLM): RU={phrases_ru}, EN={phrases_en}")
            # Объединяем для совместимости
            keywords = keywords_ru if keywords_ru else keywords_en
            phrases = phrases_ru if phrases_ru else phrases_en
        else:
            # Fallback на старые методы
            keywords = extract_keywords(original_query, query_lang)
            keywords_ru = keywords if query_lang == 'ru' else []
            keywords_en = keywords if query_lang == 'en' else []
            phrases = _extract_phrases_fallback(original_query, query_lang)
            phrases_ru = phrases if query_lang == 'ru' else []
            phrases_en = phrases if query_lang == 'en' else []
            pprint(f"🔍 Ключевые слова (fallback): {keywords}")
            pprint(f"🔍 Фразы для бустинга (fallback): {phrases}")

        # # Находим фокусное слово для каждого языка
        # focus_ru = get_focus_from_keywords(keywords_ru, 'ru', original_query) if keywords_ru else None
        # focus_en = get_focus_from_keywords(keywords_en, 'en', original_query) if keywords_en else None
        # if focus_ru:
        #     pprint(f"🔍 Фокусное слово (RU): {focus_ru}")
        # if focus_en:
        #     pprint(f"🔍 Фокусное слово (EN): {focus_en}")

        expanded_query = await _expand_query_with_glossary(
            query=original_query,
            db=db,
            workspace_ids=search_query.workspace_ids or ([search_query.workspace_id] if search_query.workspace_id else None),
            document_ids=search_query.document_ids,
        )

        pprint(f"🔍 Исходный запрос: {original_query}")
        if expanded_query != original_query:
            pprint(f"🔍 Расширенный запрос: {expanded_query}")

        # ========== ШАГ 2: Настройка параметров ==========
        limit_multiplier = settings.SEARCH_LIMIT_MULTIPLIER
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
                print(f"🔍 Qdrant point id: {point.id}, score: {point.score}")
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
            for i, c in enumerate(combined[:5]):
                pprint(f"   [{i+1}] score={c['score']:.4f}, text: {c['text'][:100]}...")

        # ========== ШАГ 6: Пост-фильтрация с фокусным словом ==========
        # if settings.ENABLE_POST_FILTERING:
        #     before_filter = len(combined)
        #     filtered = []
        #     for r in combined:
        #         chunk_lang = r.get("metadata", {}).get("language", "en")
        #         if chunk_lang == 'ru':
        #             chunk_keywords = keywords_ru
        #             focus = focus_ru
        #         else:
        #             chunk_keywords = keywords_en
        #             focus = focus_en
        #         if not chunk_keywords:
        #             filtered.append(r)
        #             continue
        #         chunk_text = r.get("text", "")
        #         lemmatized_chunk = lemmatize_text(chunk_text, chunk_lang)
        #         if is_chunk_relevant_with_focus(lemmatized_chunk, chunk_keywords, focus):
        #             filtered.append(r)
        #     combined = filtered
        #     pprint(f"🔍 После фильтрации (с учётом языка и фокусного слова): {len(combined)} чанков (было {before_filter})")


        # ========== ШАГ 7: Бустинг точных совпадений ==========
        if getattr(settings, 'ENABLE_BOOSTING', True):
            if keywords_ru or keywords_en or phrases_ru or phrases_en:
                combined = _boost_exact_matches(
                    combined,
                    original_query,
                    query_lang,
                    {"ru": keywords_ru, "en": keywords_en},
                    {"ru": phrases_ru, "en": phrases_en},
                )
                pprint(f"🔍 После бустинга точных совпадений")
        else:
            pprint(f"ℹ️ Бустинг отключён (ENABLE_BOOSTING=False)")

        # ========== ШАГ 8: Порог score ==========
        threshold = settings.SEARCH_SCORE_THRESHOLD
        if threshold > 0:
            combined = [res for res in combined if res["score"] >= threshold]

        # ========== ШАГ 9: Соседние чанки с LLM-фильтрацией (ChunkRAG) ==========
        if search_query.search_type != "fulltext" and combined:
            chunk_storage = ChunkStorageService(db)
            expanded_results = []
            seen_ids = set()
            window = settings.NEIGHBOR_WINDOW
            pprint(f"🔄 Добавление соседних чанков (window={window})...")

            # ---- 1. Добавляем основные чанки ----
            for res in combined:
                meta = res.get("metadata", {})
                doc_id = meta.get("document_id")
                rev_id = meta.get("revision_id")
                chunk_idx = meta.get("chunk_index")
                uid = f"{doc_id}_{rev_id}_{chunk_idx}" if doc_id and rev_id and chunk_idx is not None else None
                if uid:
                    seen_ids.add(uid)
                expanded_results.append(res)

            # ---- 2. Собираем всех соседей ----
            all_neighbors = []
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
                    all_neighbors.extend(neighbors)

            pprint(f"📊 Собрано {len(all_neighbors)} соседних чанков (до фильтрации)")

            # ---- 2.1. Дедупликация и сортировка соседей ----
            if all_neighbors:
                # Создаём словарь для дедупликации по uid
                unique_neighbors = {}
                for neighbor in all_neighbors:
                    n_meta = neighbor.get("metadata", {})
                    n_doc_id = n_meta.get("document_id")
                    n_rev_id = n_meta.get("revision_id")
                    n_chunk_idx = n_meta.get("chunk_index")
                    n_uid = f"{n_doc_id}_{n_rev_id}_{n_chunk_idx}" if n_doc_id and n_rev_id and n_chunk_idx is not None else None

                    if n_uid and n_uid not in seen_ids:  # не добавляем уже существующие
                        if n_uid not in unique_neighbors:
                            unique_neighbors[n_uid] = neighbor

                # Преобразуем обратно в список
                unique_neighbors_list = list(unique_neighbors.values())
                pprint(f"📊 Удалено дублей: {len(all_neighbors) - len(unique_neighbors_list)}")

                # Сортируем по score (убывание)
                unique_neighbors_list.sort(key=lambda x: x.get('score', 0), reverse=True)
                pprint(f"📊 Отсортировано {len(unique_neighbors_list)} уникальных соседей по score")

                # Ограничиваем количество для LLM
                max_neighbors_for_llm = getattr(settings, 'MAX_NEIGHBORS_FOR_LLM', 50)
                if len(unique_neighbors_list) > max_neighbors_for_llm:
                    unique_neighbors_list = unique_neighbors_list[:max_neighbors_for_llm]
                    pprint(f"🧠 Ограничено до {max_neighbors_for_llm} соседей для LLM-фильтрации")

                all_neighbors = unique_neighbors_list

            # ---- 3. LLM-фильтрация соседей (ChunkRAG) ----
            if all_neighbors and getattr(settings, 'ENABLE_NEIGHBOR_CHUNK_RAG', True):
                pprint(f"🧠 Запуск LLM-фильтрации для {len(all_neighbors)} соседних чанков...")
                filtered_neighbors = filter_chunks_with_llm(
                    all_neighbors,
                    original_query,
                    query_lang,
                    lm_client=lm_client,
                    max_chunks=None,  # уже ограничено сверху
                    chunk_preview_length=300,
                )
                pprint(f"🧠 LLM отобрала {len(filtered_neighbors)} релевантных соседних чанков")
            else:
                filtered_neighbors = all_neighbors
                if not getattr(settings, 'ENABLE_NEIGHBOR_CHUNK_RAG', True):
                    pprint("ℹ️ LLM-фильтрация соседей отключена (ENABLE_NEIGHBOR_CHUNK_RAG=False)")

            # ---- 4. Добавляем отфильтрованных соседей ----
            neighbor_count = 0
            for neighbor in filtered_neighbors:
                n_meta = neighbor.get("metadata", {})
                n_doc_id = n_meta.get("document_id")
                n_rev_id = n_meta.get("revision_id")
                n_chunk_idx = n_meta.get("chunk_index")
                n_uid = f"{n_doc_id}_{n_rev_id}_{n_chunk_idx}" if n_doc_id and n_rev_id and n_chunk_idx is not None else None

                if n_uid and n_uid not in seen_ids:
                    seen_ids.add(n_uid)
                    # Ищем соответствующий основной чанк (у которого такой же doc_id, rev_id, близкий chunk_idx)
                    parent_score = 0.01
                    for res in combined:
                        r_meta = res.get("metadata", {})
                        r_doc_id = r_meta.get("document_id")
                        r_rev_id = r_meta.get("revision_id")
                        r_chunk_idx = r_meta.get("chunk_index")
                        if (r_doc_id == n_doc_id and
                                r_rev_id == n_rev_id and
                                abs(r_chunk_idx - n_chunk_idx) <= window):
                            parent_score = res.get("score", 0.01)
                            break

                    expanded_results.append({
                        "text": neighbor["text"],
                        "score": parent_score * settings.NEIGHBOR_SCORE_MULTIPLIER,
                        "metadata": neighbor["metadata"],
                    })
                    neighbor_count += 1

            pprint(
                f"🔍 Добавлено {neighbor_count} соседних чанков (из {len(filtered_neighbors)} отфильтрованных), всего {len(expanded_results)} чанков")
            combined = expanded_results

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

    finally:

        logger.info("🔚 Завершение поиска, выгрузка моделей")

        try:

            lm_client.end_session(settings.SPELL_CHECK_MODEL)

        except Exception as e:

            logger.error(f"Ошибка завершения сессии: {e}")

        # Выгружаем агрегационную модель, если она загружена

        try:

            lm_client.unload_model(settings.AGGREGATION_MODEL)

        except Exception as e:

            logger.error(f"Ошибка выгрузки агрегационной модели: {e}")