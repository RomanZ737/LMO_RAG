"""
Chunk storage service.

Сохраняет чанки в PostgreSQL для полнотекстового поиска.
"""

from typing import List, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.chunk import Chunk


class ChunkStorageService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def save_chunks(self, chunks: List[Dict[str, Any]]) -> None:
        """Сохраняет список чанков в БД."""
        for chunk in chunks:
            meta = chunk.get("metadata", {})
            db_chunk = Chunk(
                document_id=meta.get("document_id"),
                revision_id=meta.get("revision_id"),
                text=chunk["text"],
                payload=meta,  # ← все метаданные сохраняются в поле payload
                chunk_index=meta.get("chunk_index", 0),
                page_start=meta.get("page_start"),
                page_end=meta.get("page_end"),
            )
            self.db.add(db_chunk)
        await self.db.commit()

    async def delete_chunks(self, document_id: int, revision_id: int) -> None:
        """Удаляет чанки документа по его ID."""
        from sqlalchemy import delete
        stmt = delete(Chunk).where(
            Chunk.document_id == document_id,
            Chunk.revision_id == revision_id
        )
        await self.db.execute(stmt)
        await self.db.commit()