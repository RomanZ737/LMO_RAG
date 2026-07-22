"""add_glossary_language_to_document_revisions

Revision ID: 98f53a55207f
Revises: 0af45529ad5c
Create Date: 2026-07-19 11:40:15.894986

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '98f53a55207f'
down_revision: Union[str, Sequence[str], None] = '0af45529ad5c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('document_revisions', sa.Column('glossary_language', sa.String(10), nullable=True))
    # Индекс для поля language в chunks (если не создавали ранее)
    op.execute("CREATE INDEX IF NOT EXISTS idx_chunks_language ON chunks ((payload->>'language'));")

def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_chunks_language;")
    op.drop_column('document_revisions', 'glossary_language')
