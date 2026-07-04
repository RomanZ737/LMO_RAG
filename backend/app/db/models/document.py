"""
Document model.

Описывает логический документ в системе.

Примеры:
- FCOM B777
- OM Part B A321
- MEL B737

Каждый документ может иметь несколько ревизий.
"""

from sqlalchemy import Enum
from sqlalchemy import ForeignKey
from sqlalchemy import String

from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.enums.document_type import DocumentType
from app.db.models.base_model import BaseModel


class Document(BaseModel):

    __tablename__ = "documents"

    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id"),
        nullable=False,
        index=True
    )

    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False
    )

    document_type: Mapped[DocumentType] = mapped_column(
        Enum(DocumentType),
        nullable=False
    )

    # OMA, OMB, OMD2.1 и т.п.
    document_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    # B737, B777, A321 и т.п.
    aircraft_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True
    )

    pdf_title: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True
    )

    pdf_keywords: Mapped[str | None] = mapped_column(
        String(4000),
        nullable=True
    )

    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )