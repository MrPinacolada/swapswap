"""SWAP 2.0, волна 0 (m1): сигналы вертикальной ленты магазинов и журнал просмотров.

Спека: docs/research/new-accent-2026-10-13/07-wave0-spec.md §1.2, 04-feed-vertical-signals.md §3, §5.
Первой в цепочке: ε и позиции в `shop_interactions` обнуляются через 14 дней, база колоды
(`feed_daily_stats`, следующая ревизия) теряется ежедневно.

1. `shop_interactions` += ui, gesture, source, view_ms_total, returns, exit, photos_total,
   info_kind — все nullable, без CHECK (большая таблица; значения валидирует Pydantic).
2. `shop_swipes_left` += gesture (scroll / dismiss).
3. `shop_out_clicks` += surface (без look_id: журнал по D-183 не сводится с человеком).
4. `shop_out_intents` += surface (без look_id: образ раскрывает товар, D-60/D-183).
5. Новая `shop_views`: пролёты и повторные проходы.

Откат: колонки и таблица снимаются (данные вертикальной ленты теряются — до релиза их нет).

Revision ID: 5e82ae606297
Revises: a9f2c4e7d1b3
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "5e82ae606297"
down_revision = "a9f2c4e7d1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, type_ in (
        ("ui", sa.String(8)),
        ("gesture", sa.String(12)),
        ("source", sa.String(16)),
        ("view_ms_total", sa.Integer()),
        ("returns", sa.SmallInteger()),
        ("exit", sa.String(8)),
        ("photos_total", sa.SmallInteger()),
        ("info_kind", sa.String(16)),
    ):
        op.add_column("shop_interactions", sa.Column(name, type_, nullable=True))
    op.add_column("shop_swipes_left", sa.Column("gesture", sa.String(12), nullable=True))
    op.add_column("shop_out_clicks", sa.Column("surface", sa.String(16), nullable=True))
    op.add_column("shop_out_intents", sa.Column("surface", sa.String(16), nullable=True))
    op.create_table(
        "shop_views",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_seq", sa.SmallInteger()),
        sa.Column("visible_ms", sa.Integer()),
        sa.Column("gesture", sa.String(12)),
        sa.Column("returns", sa.SmallInteger()),
        sa.Column("ui", sa.String(8)),
    )
    op.create_index("ix_shop_views_created", "shop_views", ["created_at"])
    op.create_index("ix_shop_views_user", "shop_views", ["user_id"])


def downgrade() -> None:
    op.drop_table("shop_views")
    op.drop_column("shop_out_intents", "surface")
    op.drop_column("shop_out_clicks", "surface")
    op.drop_column("shop_swipes_left", "gesture")
    for name in (
        "info_kind",
        "photos_total",
        "exit",
        "returns",
        "view_ms_total",
        "source",
        "gesture",
        "ui",
    ):
        op.drop_column("shop_interactions", name)
