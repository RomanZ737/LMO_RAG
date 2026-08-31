"""
Извлечение ключевых слов и фраз через LLM (или fallback).
"""

import json
import hashlib
import time
import logging
from typing import List, Dict
from app.core.config import settings

logger = logging.getLogger(__name__)
_keyword_phrase_cache = {}


def extract_keywords_and_phrases_llm(query: str, lm_client) -> Dict[str, List[str]]:
    if not settings.ENABLE_LLM_KEYWORD_EXTRACTION:
        return {"ru_keywords": [], "en_keywords": [], "ru_phrases": [], "en_phrases": []}

    cache_key = hashlib.md5(query.encode('utf-8')).hexdigest()
    if cache_key in _keyword_phrase_cache:
        ts, cached = _keyword_phrase_cache[cache_key]
        if time.time() - ts < settings.KEYWORD_EXTRACTION_CACHE_TTL:
            return cached

    prompt = (
        "Ты — помощник по авиационной документации. Извлеки из запроса:\n"
        "1. Ключевые слова (сущности) на русском и английском. Дай 2–3 слова.\n"
        "2. Фразы (словосочетания) на русском и английском, которые реально встречаются в документации.\n"
        "Верни JSON: {\"ru_keywords\": [...], \"en_keywords\": [...], \"ru_phrases\": [...], \"en_phrases\": [...]}.\n"
        f"\nЗапрос: {query}"
    )

    try:
        response = lm_client.chat_complete(
            messages=[{"role": "user", "content": prompt}],
            model=settings.KEYWORD_EXTRACTION_MODEL,
            temperature=settings.KEYWORD_EXTRACTION_TEMPERATURE,
            max_tokens=settings.KEYWORD_EXTRACTION_MAX_TOKENS,
            context_length=settings.KEYWORD_EXTRACTION_CONTEXT_LENGTH,
            reload_if_context_mismatch=False,
        )
        response = response.strip()

        if response.startswith("```json"):
            response = response[7:]

        if response.endswith("```"):
            response = response[:-3]

        response = response.strip()

        data = json.loads(response)
        result = {
            "ru_keywords": data.get("ru_keywords", []),
            "en_keywords": data.get("en_keywords", []),
            "ru_phrases": data.get("ru_phrases", []),
            "en_phrases": data.get("en_phrases", []),
        }
        _keyword_phrase_cache[cache_key] = (time.time(), result)
        return result
    except Exception as e:
        logger.exception(f"Ошибка извлечения ключевых слов: {e}")
        return {"ru_keywords": [], "en_keywords": [], "ru_phrases": [], "en_phrases": []}


def extract_phrases_fallback(query: str, lang: str) -> List[str]:
    # fallback-эвристика (упрощённо)
    words = query.split()
    if len(words) < 2:
        return []
    return [" ".join(words[i:i+2]) for i in range(len(words)-1)][:5]