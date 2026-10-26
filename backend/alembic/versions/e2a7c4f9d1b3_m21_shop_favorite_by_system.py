"""SWAP 2.0 (m21): признак системного сердца в `shop_favorites`.

Гейт 26.10 (tester M-8, решение владельца «ставить сердце» и «помечать как системное»): вещь,
которую «Сегодня» само кладёт в Шкаф, получает сердце — иначе её не видно ни в «Мои», ни в «Из
магазинов». Такое сердце ставит система, и учить на нём ленту нельзя: вкус, ценовой коридор, порог
пушей вкуса и популярность автопостинга читают только её сердца (`by_system = false`).

Колонка с константным умолчанием в Postgres 16 добавляется без перезаписи таблицы. Все прежние
строки — её сердца (`false`). Откат просто снимает колонку.

Revision ID: e2a7c4f9d1b3
Revises: d1d2826d2af3
Create Date: 2026-10-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e2a7c4f9d1b3"
down_revision = "d1d2826d2af3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shop_favorites",
        sa.Column("by_system", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("shop_favorites", "by_system")
