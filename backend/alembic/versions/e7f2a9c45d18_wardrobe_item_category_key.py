"""wardrobe_items.category_key — снимок атомарной категории для оси открытости (B-77).

Revision ID: e7f2a9c45d18
Revises: d9e1f5a27c31
Create Date: 2026-08-28
"""

import sqlalchemy as sa
from alembic import op

revision = "e7f2a9c45d18"
down_revision = "d9e1f5a27c31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wardrobe_items", sa.Column("category_key", sa.String(length=40), nullable=True))
    # Бэкфилл вещей из ленты: атомик источника известен через items → categories.
    op.execute(
        """
        UPDATE wardrobe_items wi
        SET category_key = c.key
        FROM items i JOIN categories c ON c.id = i.category_id
        WHERE wi.item_id = i.id AND wi.category_key IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("wardrobe_items", "category_key")
