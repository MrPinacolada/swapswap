"""shop_products.sizes_in_stock — материализованные размеры в наличии (D-0.49, фаза C)

Фаза C ленты магазинов (21-feed-personalisation §3а.2) ранжирует товар по размеру человека, а
фильтр «Мой размер» и раньше жил на `shop_skus`. Оба читали каталог коррелированным
`EXISTS (SELECT … FROM shop_skus WHERE product_id = …)` на каждую строку — seq scan по 10⁵
карточек. Решение D-0.49: read-path остаётся SQL-по-странице, а размеры материализуются в
колонку `text[]` с GIN-индексом; снятие фида пересчитывает её в `_sync_skus`.

Бэкфилл — одним UPDATE … FROM по `shop_skus`: коды `item_size` тех SKU, что в наличии
(`stock > 0` или остаток неизвестен). Карточка без таких SKU остаётся NULL — ровно как после
снятия (`shop_sync_service.sizes_in_stock`), чтобы миграция и сервис писали одно и то же.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shop_products",
        sa.Column("sizes_in_stock", postgresql.ARRAY(sa.String(24)), nullable=True),
    )
    op.execute(
        """
        UPDATE shop_products AS p
        SET sizes_in_stock = agg.sizes
        FROM (
            SELECT product_id, array_agg(DISTINCT size::text ORDER BY size::text) AS sizes
            FROM shop_skus
            WHERE size IS NOT NULL AND (stock IS NULL OR stock > 0)
            GROUP BY product_id
        ) AS agg
        WHERE agg.product_id = p.id
        """
    )
    op.create_index(
        "ix_shop_products_sizes_in_stock",
        "shop_products",
        ["sizes_in_stock"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_shop_products_sizes_in_stock", table_name="shop_products")
    op.drop_column("shop_products", "sizes_in_stock")
