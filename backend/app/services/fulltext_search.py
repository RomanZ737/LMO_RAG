"""
Full-text search service.

Выполняет полнотекстовый поиск по чанкам с учётом языка.
Поддерживает русский и английский языки, а также автоматический перевод запроса
при несовпадении языков на основе наличия кириллицы.

Улучшения (май 2026):
- Мультиязычная поддержка через детекцию языка чанка и запроса.
- Перевод запроса через LLM при наличии кириллицы для английских чанков.
- Использование конфига 'simple' для запросов с числами/кодами (только для английского без кириллицы).
- Всегда выполняется поиск по русским и английским чанкам.
"""

from typing import List, Tuple, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.lang_utils import (
    get_fulltext_config,
)


def _fix_encoding(text: str) -> str:
    if not text:
        return text
    try:
        text.encode('utf-8')
        return text
    except UnicodeEncodeError:
        try:
            return text.encode('latin-1').decode('cp1251')
        except:
            try:
                return text.encode('latin-1').decode('utf-8')
            except:
                return text


class FullTextSearchService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def search(
        self,
        query: str,
        workspace_ids: Optional[List[int]] = None,
        document_type: Optional[str] = None,
        document_ids: Optional[List[int]] = None,
        limit: int = 10,
        offset: int = 0,
    ) -> Tuple[List[dict], int]:

        # Всегда ищем по русским и английским чанкам (кросс-языковой поиск)
        languages = ['ru', 'en']

        all_items = []
        total_count = 0

        for lang in languages:
            # Получаем конфиг и запрос для этого языка (вся логика перевода внутри)
            config_name, actual_query = get_fulltext_config(query, lang)
            if actual_query is None:
                actual_query = query
                config_name = 'simple'

            # Фильтр по языку чанка (если язык не указан, считаем английским – fallback)
            lang_filter = f"AND (chunks.payload->>'language' = '{lang}' OR chunks.payload->>'language' IS NULL)"

            # Строим общие фильтры
            filters = []
            params = {
                "config": config_name,
                "query_text": actual_query,
                "limit": limit,
                "offset": offset,
            }

            if workspace_ids:
                filters.append("documents.workspace_id = ANY(:workspace_ids)")
                params["workspace_ids"] = list(workspace_ids)

            if document_type:
                filters.append("documents.document_type = :document_type")
                params["document_type"] = document_type

            if document_ids:
                filters.append("chunks.document_id = ANY(:document_ids)")
                params["document_ids"] = list(document_ids)

            where_clause = " AND ".join(filters) if filters else "1=1"

            # Полнотекстовый SQL-запрос с фильтром по языку
            sql_search = f"""
                SELECT
                    chunks.id,
                    chunks.text,
                    chunks.payload,
                    ts_rank(
                        to_tsvector(:config, chunks.text),
                        plainto_tsquery(:config, :query_text)
                    ) AS rank
                FROM chunks
                JOIN documents ON documents.id = chunks.document_id
                WHERE {where_clause}
                  AND to_tsvector(:config, chunks.text) @@ plainto_tsquery(:config, :query_text)
                  {lang_filter}
                ORDER BY rank DESC
                LIMIT :limit OFFSET :offset
            """

            sql_count = f"""
                SELECT COUNT(*)
                FROM chunks
                JOIN documents ON documents.id = chunks.document_id
                WHERE {where_clause}
                  AND to_tsvector(:config, chunks.text) @@ plainto_tsquery(:config, :query_text)
                  {lang_filter}
            """

            # Логируем запрос для отладки
            print(f"🔍 Полнотекстовый поиск для языка {lang}: конфиг={config_name}, запрос={actual_query[:100]}...")

            # Выполняем запросы
            count_result = await self.db.execute(text(sql_count), params)
            lang_count = count_result.scalar() or 0
            total_count += lang_count

            if lang_count > 0:
                result = await self.db.execute(text(sql_search), params)
                rows = result.all()
                for row in rows:
                    all_items.append({
                        "id": row.id,
                        "text": _fix_encoding(row.text),
                        "score": float(row.rank) if row.rank is not None else 0.0,
                        "metadata": row.payload,
                    })

        # Сортируем все результаты по убыванию score
        all_items.sort(key=lambda x: x["score"], reverse=True)
        # Обрезаем до limit (уже сделано в SQL, но на всякий случай)
        all_items = all_items[:limit]

        return all_items, total_count