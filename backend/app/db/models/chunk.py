"""
Chunk model.

Хранит текст чанков и метаданные для полнотекстового поиска.
"""

from sqlalchemy import Column, Integer, String, Text, JSON, ForeignKey, Index
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base_model import BaseModel


class Chunk(BaseModel):
    __tablename__ = "chunks"

    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document_revisions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int] = mapped_column(Integer, nullable=True)

    # Для полнотекстового поиска (GIN индекс)
    __table_args__ = (
        Index("idx_chunks_text_fts", "text", postgresql_using="gin"),
    )