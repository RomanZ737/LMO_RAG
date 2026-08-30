"""
Исправление опечаток через LLM.
"""

import hashlib
import time
import logging
from app.core.config import settings

logger = logging.getLogger(__name__)
_spell_cache = {}


def correct_spelling_with_llm(query: str, lm_client) -> str:
    if not settings.ENABLE_LLM_SPELL_CHECK:
        return query

    cache_key = hashlib.md5(query.encode('utf-8')).hexdigest()
    if cache_key in _spell_cache:
        ts, cached = _spell_cache[cache_key]
        if time.time() - ts < settings.SPELL_CHECK_CACHE_TTL:
            logger.info(f"Исправление опечаток взято из кэша: '{query}' -> '{cached}'")
            return cached

    prompt = (
        "Ты — профессиональный авиационный ассистент. Исправь только явные орфографические ошибки в запросе пользователя. "
        "НЕ ЗАМЕНЯЙ авиационные термины на синонимы. "
        "Сохрани все английские термины в оригинале. "
        "Верни только исправленный текст."
        f"\n\nЗапрос: {query}"
    )

    try:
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
            corrected = query
        _spell_cache[cache_key] = (time.time(), corrected)
        return corrected
    except Exception as e:
        logger.exception(f"Ошибка исправления опечаток: {e}")
        return query