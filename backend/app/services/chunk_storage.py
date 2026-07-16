"""
Chunk storage service.

Сохраняет чанки в PostgreSQL для полнотекстового поиска.
"""

from typing import List, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete
from sqlalchemy import select, delete
from app.db.models.chunk import Chunk


def sanitize_text(text: str) -> str:
    """
    Удаляет недопустимые символы, которые могут нарушить кодировку UTF-8 в PostgreSQL.
    В частности, удаляет нулевой байт (\\x00).
    """
    if not text:
        return text
    # Удаляем нулевой байт и другие управляющие символы, которые могут вызвать проблемы
    return text.replace('\x00', '').replace('\u0000', '')


def sanitize_payload(payload: Any) -> Any:
    """
    Рекурсивно очищает все строки в payload (словаре) от запрещённых символов.
    """
    if isinstance(payload, dict):
        return {k: sanitize_payload(v) for k, v in payload.items()}
    elif isinstance(payload, list):
        return [sanitize_payload(item) for item in payload]
    elif isinstance(payload, str):
        return sanitize_text(payload)
    else:
        return payload


class ChunkStorageService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_neighbor_chunks(
            self,
            document_id: int,
            revision_id: int,
            chunk_index: int,
            window: int = 1,
    ) -> List[Dict[str, Any]]:
        """
        Возвращает соседние чанки (window слева и справа) для заданного чанка.
        """
        from sqlalchemy import select

        # Получаем чанки с индексами в диапазоне [chunk_index - window, chunk_index + window]
        # Исключаем сам чанк (чтобы не дублировать)
        stmt = select(Chunk).where(
            Chunk.document_id == document_id,
            Chunk.revision_id == revision_id,
            Chunk.chunk_index >= chunk_index - window,
            Chunk.chunk_index <= chunk_index + window,
            Chunk.chunk_index != chunk_index,
        ).order_by(Chunk.chunk_index)

        result = await self.db.execute(stmt)
        chunks = result.scalars().all()

        # Преобразуем в словари
        neighbor_list = []
        for ch in chunks:
            neighbor_list.append({
                "id": ch.id,
                "text": ch.text,
                "metadata": ch.payload,  # содержит все метаданные
            })
        return neighbor_list



    async def save_chunks(self, chunks: List[Dict[str, Any]]) -> None:
        """Сохраняет список чанков в БД, предварительно очищая текст и метаданные."""
        for chunk in chunks:
            meta = chunk.get("metadata", {})
            # Очищаем текст чанка
            text = sanitize_text(chunk.get("text", ""))
            # Очищаем payload (рекурсивно)
            meta = sanitize_payload(meta)

            db_chunk = Chunk(
                document_id=meta.get("document_id"),
                revision_id=meta.get("revision_id"),
                text=text,
                payload=meta,  # все метаданные сохраняются в поле payload
                chunk_index=meta.get("chunk_index", 0),
                page_start=meta.get("page_start"),
                page_end=meta.get("page_end"),
            )
            self.db.add(db_chunk)
        await self.db.commit()

    async def delete_chunks(self, document_id: int, revision_id: int) -> None:
        """Удаляет чанки документа по его ID."""
        stmt = delete(Chunk).where(
            Chunk.document_id == document_id,
            Chunk.revision_id == revision_id
        )
        await self.db.execute(stmt)
        await self.db.commit()