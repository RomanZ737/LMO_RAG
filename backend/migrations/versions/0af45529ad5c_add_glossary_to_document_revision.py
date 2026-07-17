"""add glossary to document_revision

Revision ID: 0af45529ad5c
Revises: 53f0bddec2ef
Create Date: 2026-07-16 12:34:56.789012

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '0af45529ad5c'
down_revision = '53f0bddec2ef'  # предыдущая миграция
branch_labels = None
depends_on = None


def upgrade():
    # Добавляем только колонку glossary
    op.add_column('document_revisions', sa.Column('glossary', sa.JSON(), nullable=True))


def downgrade():
    op.drop_column('document_revisions', 'glossary')