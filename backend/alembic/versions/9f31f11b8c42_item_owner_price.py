"""items.system_price_points + owner_price_points — отдающий снижает цену (D-150, 2026-09-24).

Revision ID: 9f31f11b8c42
Revises: a5df84339801
Create Date: 2026-09-24

Две nullable-колонки без дефолта. Бэкфилл: `system_price_points = price_points` у всех вещей с
ценой — до этого дня итоговая цена и была системной (снижать было нельзя). Таблица items
небольшая (тысячи строк), UPDATE одним запросом.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "9f31f11b8c42"
down_revision = "a5df84339801"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("system_price_points", sa.Integer(), nullable=True))
    op.add_column("items", sa.Column("owner_price_points", sa.Integer(), nullable=True))
    op.execute("UPDATE items SET system_price_points = price_points WHERE price_points IS NOT NULL")


def downgrade() -> None:
    # Итоговая цена остаётся в price_points — снижение переживает откат как обычная цена.
    op.drop_column("items", "owner_price_points")
    op.drop_column("items", "system_price_points")
