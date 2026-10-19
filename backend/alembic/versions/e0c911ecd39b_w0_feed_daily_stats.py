"""SWAP 2.0, волна 0 (m2): дневная сводка колоды без людей (решение 9).

Спека §1.2, 04-feed-vertical-signals.md §6–§7. Без `user_id` по построению. Строка уходов
в магазин — сентинелы `depth_bucket='all'`, `ui='all'`, `explore=false`, `page_seq=0` (в PK NULL
нельзя; у `shop_out_clicks` нет позиции и признака ε). Наполняет крон `workers/feed_stats.py`.

Откат: таблица снимается.

Revision ID: e0c911ecd39b
Revises: 5e82ae606297
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e0c911ecd39b"
down_revision = "5e82ae606297"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feed_daily_stats",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("ui", sa.String(8), primary_key=True),
        sa.Column("explore", sa.Boolean(), primary_key=True),
        sa.Column("depth_bucket", sa.String(6), primary_key=True),
        sa.Column("page_seq", sa.SmallInteger(), primary_key=True),
        *(
            sa.Column(name, sa.Integer(), nullable=False, server_default="0")
            for name in (
                "shows",
                "hearts",
                "skips",
                "wardrobe",
                "out_clicks",
                "dwell_fast_count",
                "exhausted_shows",
                "exhausted_shows_nofilter",
            )
        ),
        sa.Column("dwell_ms_sum", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("feed_daily_stats")
