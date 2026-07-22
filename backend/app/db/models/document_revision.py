"""
Document revision model.

Описывает конкретную ревизию (версию) документа.

Примеры:
- FCOM Rev.58
- FCOM Rev.59
- OM-B777 Rev.42

Именно ревизия связана с конкретным PDF-файлом.
"""

from datetime import date
from sqlalchemy import Column, JSON
from sqlalchemy import (
                Date,
                ForeignKey,
                Integer,
                String,
                Column,
        )

from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.models.base_model import BaseModel
from app.db.enums.processing_status import ProcessingStatus


class DocumentRevision(BaseModel):

    __tablename__ = "document_revisions"

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id"),
        nullable=False,
        index=True
    )

    revision_number: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )

    revision_label: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    effective_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True
    )

    file_name: Mapped[str] = mapped_column(
        String(500),
        nullable=False
    )

    file_path: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )

    checksum: Mapped[str] = mapped_column(
        String(128),
        nullable=False
    )

    page_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    file_size: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )

    processing_status = Column(
        String(20),
        default=ProcessingStatus.PENDING.value,
        nullable=False
    )

    glossary = Column(JSON, nullable=True)  # Хранит словарь {термин: определение}

    glossary_language: Mapped[str | None] = mapped_column(String(10), nullable=True)