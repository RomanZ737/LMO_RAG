"""
Chunk filtering service.
Общая логика LLM-фильтрации чанков (ChunkRAG) для агрегации и соседних чанков.
"""

import json
import logging
from typing import List, Dict, Any, Optional
from app.core.config import settings
from app.clients.lmstudio_sdk_client import get_client

logger = logging.getLogger(__name__)


def filter_chunks_with_llm(
        chunks: List[Dict[str, Any]],
        query: str,
        lang: str,
        lm_client=None,
        max_chunks: Optional[int] = None,
        chunk_preview_length: int = 500,
) -> List[Dict[str, Any]]:
    """
    Фильтрует чанки через LLM (ChunkRAG).
    Возвращает только те чанки, которые LLM сочла релевантными.
    Если LLM недоступна — возвращает все чанки (fallback).

    Args:
        chunks: список чанков для фильтрации
        query: поисковый запрос
        lang: язык запроса (ru/en)
        lm_client: клиент LM Studio (если None, создаётся через get_client())
        max_chunks: максимальное число чанков для обработки (если None, берётся из настроек)
        chunk_preview_length: длина превью чанка для LLM

    Returns:
        Отфильтрованный список чанков
    """
    if not chunks:
        return chunks

    # Если клиент не передан, используем глобальный
    if lm_client is None:
        lm_client = get_client()

    # Ограничиваем количество чанков для обработки
    if max_chunks is None:
        max_chunks = getattr(settings, 'CHUNK_RAG_MAX_CHUNKS', 20)

    if len(chunks) > max_chunks:
        chunks = chunks[:max_chunks]
        print(f"🧠 ChunkRAG: ограничено до {max_chunks} чанков для LLM-фильтрации")

    # Подготавливаем текст для LLM
    chunk_texts = []
    for idx, chunk in enumerate(chunks):
        text = chunk.get('text', '')
        truncated = text[:chunk_preview_length] + ('...' if len(text) > chunk_preview_length else '')
        chunk_texts.append(f"{idx + 1}. {truncated}")

    prompt = (
            f"Ты — строгий ассистент по авиационной документации. Оцени релевантность каждого фрагмента текста к запросу пользователя.\n"
            f"Запрос: \"{query}\"\n\n"
            f"Фрагменты текста (каждый начинается с номера):\n"
            + "\n".join(chunk_texts) +
            "\n\nОтветь в формате JSON: {\"relevant\": [номера релевантных фрагментов]}.\n"
            "Включай фрагмент, если он напрямую отвечает на запрос или содержит ключевую информацию по теме.\n"
            "Не включай фрагменты, которые лишь косвенно связаны или не содержат полезной информации.\n"
            "Если ни один не релевантен, верни пустой список.\n"
            "Верни только JSON."
    )

    try:
        response = lm_client.chat_complete(
            messages=[{"role": "user", "content": prompt}],
            model=getattr(settings, 'CHUNK_RAG_MODEL', settings.SPELL_CHECK_MODEL),
            temperature=0.0,
            max_tokens=getattr(settings, 'CHUNK_RAG_MAX_TOKENS', 100),
            context_length=getattr(settings, 'CHUNK_RAG_CONTEXT_LENGTH', 16384),
            reload_if_context_mismatch=True,
        )
        data = json.loads(response.strip())
        relevant_indices = data.get('relevant', [])

        # Преобразуем в нулевые индексы с защитой от float и других типов
        filtered = []
        for i in relevant_indices:
            try:
                idx = int(i)
                if 1 <= idx <= len(chunks):
                    filtered.append(chunks[idx - 1])
            except (ValueError, TypeError):
                continue

        print(f"🧠 ChunkRAG: из {len(chunks)} чанков отобрано {len(filtered)} релевантных")
        return filtered
    except Exception as e:
        print(f"⚠️ Ошибка при LLM-фильтрации чанков: {e}")
        return chunks  # fallback