"""shop_tables_d0_36 — таблицы SWAP Shop: магазины, товары, SKU, карта категорий, сохранённые,
скрытые, уходы к магазину (D-0.36, docs/research/shop-transition-2026-09-18/19-feed-mapping.md §2).

Товары НЕ в `items` — своя семёрка таблиц с префиксом `shop_`; общее с вещами только
`categories.key`. Деньги — целые рубли, время — UTC. Все таблицы новые, данных не трогает,
бэкфилла нет. Тип `item_size` (D-52) переиспользуется для `shop_skus.size` и здесь не создаётся.

Revision ID: a7c3e9f1d2b4
Revises: b3c8d1e57a24
Create Date: 2026-09-21 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c3e9f1d2b4"
down_revision: str | None = "b3c8d1e57a24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# create_type=False: типы создаются явно (checkfirst) в upgrade(); иначе create_table выпустил бы
# второй CREATE TYPE и упал с DuplicateObjectError.
shop_network = postgresql.ENUM("ADMITAD", "GDESLON", name="shop_network", create_type=False)
shop_placement = postgresql.ENUM("MAIN", "KIDS", "BOTH", name="shop_placement", create_type=False)
shop_product_status = postgresql.ENUM(
    "ACTIVE", "UNMAPPED", "HIDDEN", "SOLD_OUT", name="shop_product_status", create_type=False
)
shop_category_map_status = postgresql.ENUM(
    "AUTO", "MANUAL", "IGNORED", "PENDING", name="shop_category_map_status", create_type=False
)
# Уже существует с D-52 (items.size) — только ссылаемся, не создаём и не дропаем.
item_size = postgresql.ENUM(name="item_size", create_type=False)


def _id_created() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def _updated_at() -> sa.Column[object]:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    bind = op.get_bind()
    shop_network.create(bind, checkfirst=True)
    shop_placement.create(bind, checkfirst=True)
    shop_product_status.create(bind, checkfirst=True)
    shop_category_map_status.create(bind, checkfirst=True)

    # Магазин в сети — одна строка на коннектор (D-0.32).
    op.create_table(
        "shop_stores",
        *_id_created(),
        sa.Column("connector_key", sa.String(60), nullable=False),
        sa.Column("network", shop_network, nullable=False),
        sa.Column("external_id", sa.String(60), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("legal_name", sa.String(300), nullable=True),
        sa.Column("inn", sa.String(12), nullable=True),
        sa.Column("site_url", sa.String(500), nullable=True),
        sa.Column("logo_url", sa.String(500), nullable=True),
        sa.Column("ad_mark_text", sa.String(300), nullable=True),
        sa.Column("erid_default", sa.String(60), nullable=True),
        sa.Column(
            "cities", postgresql.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("placement", shop_placement, nullable=False, server_default="MAIN"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_stats", postgresql.JSONB(), nullable=True),
        _updated_at(),
        sa.UniqueConstraint("connector_key", name="uq_shop_stores_connector_key"),
    )

    # Карточка = модель × цвет; upsert по (store_id, external_key).
    op.create_table(
        "shop_products",
        *_id_created(),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_key", sa.String(120), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("vendor", sa.String(120), nullable=True),
        sa.Column(
            "category_key",
            sa.String(40),
            sa.ForeignKey("categories.key", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("external_category_id", sa.String(60), nullable=True),
        sa.Column("external_category_path", sa.String(500), nullable=True),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("old_price", sa.Integer(), nullable=True),
        sa.Column(
            "pictures", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("picture_blur", sa.String(500), nullable=True),
        sa.Column(
            "attrs", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("has_sizes", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("out_url", sa.String(2000), nullable=False),
        sa.Column("destination_url", sa.String(2000), nullable=True),
        sa.Column("erid", sa.String(60), nullable=True),
        sa.Column("available", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("status", shop_product_status, nullable=False, server_default="UNMAPPED"),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("missing_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_hash", sa.String(64), nullable=True),
        _updated_at(),
        sa.UniqueConstraint("store_id", "external_key", name="uq_shop_product_store_external"),
    )
    op.create_index("ix_shop_products_store_status", "shop_products", ["store_id", "status"])
    op.create_index("ix_shop_products_category_key", "shop_products", ["category_key"])
    op.create_index("ix_shop_products_last_seen_at", "shop_products", ["last_seen_at"])

    # Размер внутри карточки (есть у Finn Flare, нет у Zarina).
    op.create_table(
        "shop_skus",
        *_id_created(),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(120), nullable=False),
        sa.Column("size_label", sa.String(40), nullable=False),
        sa.Column("size", item_size, nullable=True),
        sa.Column("stock", sa.Integer(), nullable=True),
        sa.Column("price", sa.Integer(), nullable=True),
        sa.Column("out_url", sa.String(2000), nullable=True),
        _updated_at(),
        sa.UniqueConstraint("product_id", "external_id", name="uq_shop_sku_product_external"),
    )

    # Узел фида → наш атомик, по магазину; PENDING = очередь CRM.
    op.create_table(
        "shop_category_map",
        *_id_created(),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_category_id", sa.String(60), nullable=False),
        sa.Column("external_path", sa.String(500), nullable=True),
        sa.Column(
            "category_key",
            sa.String(40),
            sa.ForeignKey("categories.key", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", shop_category_map_status, nullable=False, server_default="PENDING"),
        sa.Column(
            "decided_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        _updated_at(),
        sa.UniqueConstraint(
            "store_id", "external_category_id", name="uq_shop_category_map_store_external"
        ),
    )

    # Сохранённые товары (свайп вправо, D-0.21) — без холда, без баллов.
    op.create_table(
        "shop_favorites",
        *_id_created(),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("saved_price", sa.Integer(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "product_id", name="uq_shop_favorite_user_product"),
    )
    op.create_index("ix_shop_favorites_product_id", "shop_favorites", ["product_id"])
    op.create_index("ix_shop_favorites_user_created", "shop_favorites", ["user_id", "created_at"])

    # Скрытые на 7 дней (свайп влево, D-0.9).
    op.create_table(
        "shop_swipes_left",
        *_id_created(),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "product_id", name="uq_shop_swipe_left_user_product"),
    )
    op.create_index("ix_shop_swipes_left_product_id", "shop_swipes_left", ["product_id"])
    op.create_index("ix_shop_swipes_left_user_until", "shop_swipes_left", ["user_id", "until"])

    # Уходы к магазину: только subid (хэш сессии), без FK на users (D-0.11 / 08-ui-final §0).
    op.create_table(
        "shop_out_clicks",
        *_id_created(),
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sku_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_skus.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("subid", sa.String(64), nullable=False),
    )
    op.create_index("ix_shop_out_clicks_product_id", "shop_out_clicks", ["product_id"])
    op.create_index("ix_shop_out_clicks_created_at", "shop_out_clicks", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_index("ix_shop_out_clicks_created_at", table_name="shop_out_clicks")
    op.drop_index("ix_shop_out_clicks_product_id", table_name="shop_out_clicks")
    op.drop_table("shop_out_clicks")
    op.drop_index("ix_shop_swipes_left_user_until", table_name="shop_swipes_left")
    op.drop_index("ix_shop_swipes_left_product_id", table_name="shop_swipes_left")
    op.drop_table("shop_swipes_left")
    op.drop_index("ix_shop_favorites_user_created", table_name="shop_favorites")
    op.drop_index("ix_shop_favorites_product_id", table_name="shop_favorites")
    op.drop_table("shop_favorites")
    op.drop_table("shop_category_map")
    op.drop_table("shop_skus")
    op.drop_index("ix_shop_products_last_seen_at", table_name="shop_products")
    op.drop_index("ix_shop_products_category_key", table_name="shop_products")
    op.drop_index("ix_shop_products_store_status", table_name="shop_products")
    op.drop_table("shop_products")
    op.drop_table("shop_stores")
    # `item_size` не трогаем — он принадлежит items.size (D-52).
    shop_category_map_status.drop(bind, checkfirst=True)
    shop_product_status.drop(bind, checkfirst=True)
    shop_placement.drop(bind, checkfirst=True)
    shop_network.drop(bind, checkfirst=True)
