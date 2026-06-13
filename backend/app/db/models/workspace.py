from sqlalchemy import Boolean
from sqlalchemy import Enum
from sqlalchemy import ForeignKey
from sqlalchemy import String

from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.enums.workspace_type import WorkspaceType
from app.db.models.base_model import BaseModel


class Workspace(BaseModel):

    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    description: Mapped[str | None] = mapped_column(
        String(2000),
        nullable=True
    )

    workspace_type: Mapped[WorkspaceType] = mapped_column(
        Enum(WorkspaceType),
        default=WorkspaceType.CUSTOM
    )

    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )

    is_public: Mapped[bool] = mapped_column(
        Boolean,
        default=False
    )