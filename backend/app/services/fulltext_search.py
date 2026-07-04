"""
Full-text search service.

Выполняет полнотекстовый поиск по чанкам с поддержкой фильтрации по нескольким workspace и document IDs.
"""

from typing import List, Tuple, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text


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
        workspace_ids: Optional[List[int]] = None,    # изменено: теперь список
        document_type: Optional[str] = None,
        document_ids: Optional[List[int]] = None,     # новое поле
        limit: int = 10,
        offset: int = 0,
    ) -> Tuple[List[dict], int]:
        # Формируем фильтры и параметры
        filters = []
        params = {
            "query": query,
            "limit": limit,
            "offset": offset,
        }

        # Фильтр по нескольким workspace
        if workspace_ids:
            filters.append("documents.workspace_id = ANY(:workspace_ids)")
            params["workspace_ids"] = list(workspace_ids)

        # Фильтр по типу документа (один)
        if document_type:
            filters.append("documents.document_type = :document_type")
            params["document_type"] = document_type

        # Фильтр по нескольким документам
        if document_ids:
            filters.append("chunks.document_id = ANY(:document_ids)")
            params["document_ids"] = list(document_ids)

        where_clause = " AND ".join(filters) if filters else "1=1"

        # Основной запрос с параметром :query
        sql = f"""
            SELECT
                chunks.id,
                chunks.text,
                chunks.payload,
                ts_rank(
                    to_tsvector('russian', chunks.text),
                    plainto_tsquery('russian', :query)
                ) AS rank
            FROM chunks
            JOIN documents ON documents.id = chunks.document_id
            WHERE {where_clause}
              AND to_tsvector('russian', chunks.text) @@ plainto_tsquery('russian', :query)
            ORDER BY rank DESC
            LIMIT :limit OFFSET :offset
        """
        stmt = text(sql)

        count_sql = f"""
            SELECT COUNT(*)
            FROM chunks
            JOIN documents ON documents.id = chunks.document_id
            WHERE {where_clause}
              AND to_tsvector('russian', chunks.text) @@ plainto_tsquery('russian', :query)
        """
        count_stmt = text(count_sql)

        # Логирование (для отладки)
        print("🔍 SQL (main):", sql)
        print("🔍 Params (main):", params)

        # Выполняем
        total = await self.db.scalar(count_stmt, params)
        result = await self.db.execute(stmt, params)
        rows = result.all()

        items = []
        for row in rows:
            raw_text = row.text
            fixed_text = _fix_encoding(raw_text)
            items.append({
                "id": row.id,
                "text": fixed_text,
                "score": float(row.rank) if row.rank is not None else 0.0,
                "metadata": row.payload,
            })

        return items, total or 0