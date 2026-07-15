"""add_processing_status_to_document_revisions

Revision ID: 53f0bddec2ef
Revises: 2c92f45772b9
Create Date: 2026-07-09 13:29:32.078315

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '53f0bddec2ef'
down_revision: Union[str, Sequence[str], None] = '2c92f45772b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    # Добавляем столбец с дефолтным значением 'pending'
    op.add_column(
        'document_revisions',
        sa.Column('processing_status', sa.String(20), nullable=False, server_default='pending')
    )


def downgrade():
    op.drop_column('document_revisions', 'processing_status')
