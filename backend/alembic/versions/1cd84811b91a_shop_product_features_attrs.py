"""shop_product_features + shop_attr_cache + shop_stores.ai_processing_disabled (план ленты
25.09, Ф3: атрибуты Shop через Sonnet, запасной путь цвета из фида).

Аддитивная: две новые таблицы и одна колонка с server_default. Старый код их не читает, новый
не требует строк — пустые таблицы значат «признаков ещё нет» (фид заполнит ночное снятие,
Sonnet — партия `shop_frames`). backend и worker можно выкатывать в любом порядке.

Revision ID: 1cd84811b91a
Revises: 60e6fa623779
Create Date: 2026-09-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "1cd84811b91a"
down_revision = "60e6fa623779"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shop_stores",
        sa.Column("ai_processing_disabled", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_table(
        "shop_product_features",
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "store_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_stores.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(8), server_default="feed", nullable=False),
        sa.Column("feed_color", sa.String(16)),
        sa.Column("feed_gender", sa.String(8)),
        sa.Column("price_band", sa.SmallInteger()),
        sa.Column("color_primary", sa.String(16)),
        sa.Column("color_secondary", sa.String(16)),
        sa.Column("color_confidence", sa.Float()),
        sa.Column("print", sa.String(16)),
        sa.Column("fit", sa.String(16)),
        sa.Column("length", sa.String(16)),
        sa.Column("silhouette", sa.String(16)),
        sa.Column("material_look", sa.String(16)),
        sa.Column("style_tags", postgresql.ARRAY(sa.String(16))),
        sa.Column("warmth", sa.String(8)),
        sa.Column("kids_gender", sa.String(8)),
        sa.Column("attrs_confidence", sa.Float()),
        sa.Column("version", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("sig", sa.String(16)),
        sa.Column("cache_key", sa.String(100)),
        sa.Column("model", sa.String(80)),
        sa.Column("batch_id", sa.String(80)),
        sa.Column("attrs_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("attempt_sig", sa.String(16)),
        sa.Column("error", sa.String(120)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("source IN ('feed', 'sonnet')", name="ck_shop_product_features_source"),
    )
    op.create_index("ix_shop_product_features_store", "shop_product_features", ["store_id"])
    op.create_index("ix_shop_product_features_cache_key", "shop_product_features", ["cache_key"])
    op.create_table(
        "shop_attr_cache",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("attrs", postgresql.JSONB(), nullable=False),
        sa.Column(
            "store_ids",
            postgresql.ARRAY(sa.BigInteger()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("model", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("shop_attr_cache")
    op.drop_index("ix_shop_product_features_cache_key", table_name="shop_product_features")
    op.drop_index("ix_shop_product_features_store", table_name="shop_product_features")
    op.drop_table("shop_product_features")
    op.drop_column("shop_stores", "ai_processing_disabled")
