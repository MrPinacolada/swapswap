"""shop_out_intents + user_store_taste — фаза B алгоритма ленты Shop (D-0.49, 21-feed-personalisation §3а.1)

Две таблицы, обе про человека, обе живут по правилам ПД (юрист §5).

`shop_out_intents` — намерение: человек ушёл из карточки на сайт магазина. Самый сильный сигнал
вкуса в ленте магазинов (+4 в ночной лесенке). Отдельная таблица, а не колонка `user_id` в
`shop_out_clicks`: журнал уходов держит только `subid` (хэш сессии, D-60), и `user_id` рядом с ним
появиться не должен — иначе партнёрская цепочка становится обратимой до человека. Здесь
наоборот: `user_id` есть, `subid` нет и не будет. `category_key` и `store_id` — снимок на момент
ухода: карточку могут снять (`product_id` SET NULL), а вкус должен пережить чистку каталога.
Хранение 120 дней (`shop_intent_retention_days`), при удалении аккаунта и при включении
выключателя `users.shop_personalization_opt_out` — сразу.

`user_store_taste` — ночной агрегат «насколько нравится магазин»: Σ по парам лесенки магазинов ×
затухание, суммой по `store_id`. Без сезона (любовь к магазину не сезонна). В ленте — малым
весом внутри яруса: квота на магазин остаётся жёстким пределом.

Revision ID: c8d9e0f1a2b3
Revises: d1f4a7c92b60
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "d1f4a7c92b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shop_out_intents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("category_key", sa.String(length=40), nullable=True),
    )
    # Пересчёт читает «намерения человека за окно», ретеншн — хвост по `created_at`; ведущая
    # колонка покрывает и чистку при удалении аккаунта, и выключатель.
    op.create_index(
        "ix_shop_out_intents_user_created", "shop_out_intents", ["user_id", "created_at"]
    )
    # Для SET NULL при удалении товара: без индекса база сканирует таблицу на каждое удаление.
    op.create_index("ix_shop_out_intents_product_id", "shop_out_intents", ["product_id"])

    op.create_table(
        "user_store_taste",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("taste_score", sa.Float(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("user_store_taste")
    op.drop_index("ix_shop_out_intents_product_id", table_name="shop_out_intents")
    op.drop_index("ix_shop_out_intents_user_created", table_name="shop_out_intents")
    op.drop_table("shop_out_intents")
