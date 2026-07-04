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

from sqlalchemy import Date
from sqlalchemy import ForeignKey
from sqlalchemy import Integer
from sqlalchemy import String

from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.models.base_model import BaseModel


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