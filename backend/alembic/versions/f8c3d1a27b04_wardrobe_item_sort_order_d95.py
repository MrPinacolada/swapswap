"""D-95: ручной порядок вещей внутри шкафа (sort_order).

Revision ID: f8c3d1a27b04
Revises: e5b2c7a91d03
Create Date: 2026-08-16
"""

import sqlalchemy as sa
from alembic import op

revision = "f8c3d1a27b04"
down_revision = "e5b2c7a91d03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wardrobe_items", sa.Column("sort_order", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("wardrobe_items", "sort_order")
