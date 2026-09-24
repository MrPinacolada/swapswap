"""wardrobe: товар магазина в шкафу до покупки (источник SHOP_PRODUCT)

Владелец 22.09: «в этом и смысл, что ты смотришь, как вещь вписывается до покупки». Товар
магазина-партнёра заводится в гардероб тем же снимком, что вещь из ленты Даром, и дальше живёт
как обычная вещь шкафа — примерка, образы, погода. Отдать её даром нельзя: физически её у
человека нет (гард в `wardrobe_service.publishable_own_item`).

Три изменения схемы:

1. значение `SHOP_PRODUCT` в enum `wardrobe_source_type`;
2. `wardrobe_items.shop_product_id` → `shop_products.id` ON DELETE SET NULL (+ индекс). SET NULL,
   а не CASCADE: снятие фида уносит карточку товара, а вещь в шкафу обязана это пережить —
   гаснет только ссылка «в магазин», снимок фото и названия живёт дальше;
3. партиал-уникальный `uq_wardrobe_user_shop_product` — идемпотентность повторного тапа «в
   гардероб», зеркало `uq_wardrobe_user_feed_item`.

`ALTER TYPE ... ADD VALUE` идёт в СВОЁМ autocommit-блоке (прецедент e2c7b419a6f3), а не просто в
транзакции миграции: партиал-индекс ниже держит `source_type = 'SHOP_PRODUCT'` в предикате, то
есть ИСПОЛЬЗУЕТ новое значение — а этого PostgreSQL в той же транзакции не разрешает. Обычный
`op.execute` без блока прошёл бы тихо до `create_index` и упал бы уже на нём.

Обратимость. `downgrade()` снимает индекс и колонку; значение енума НЕ удаляется — в PostgreSQL
`ALTER TYPE ... DROP VALUE` не существует вовсе, а пересоздание типа с переписыванием всех
колонок ради отката дороже, чем лишняя строка в каталоге. Осиротевшего значения бояться нечего:
строки с ним уходят вместе с колонкой (откат обязан их снести — без `shop_product_id` вещь
магазина теряет единственную связь с каталогом и превращается в кадр без происхождения).

Revision ID: b3f7d1a95c20
Revises: a1c4e7f2b9d3
Create Date: 2026-09-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b3f7d1a95c20"
down_revision = "a1c4e7f2b9d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE wardrobe_source_type ADD VALUE IF NOT EXISTS 'SHOP_PRODUCT'")
    op.add_column(
        "wardrobe_items",
        sa.Column(
            "shop_product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_wardrobe_items_shop_product_id", "wardrobe_items", ["shop_product_id"], unique=False
    )
    op.create_index(
        "uq_wardrobe_user_shop_product",
        "wardrobe_items",
        ["user_id", "shop_product_id"],
        unique=True,
        postgresql_where=sa.text("source_type = 'SHOP_PRODUCT'"),
    )


def downgrade() -> None:
    # Сначала строки, потом колонка: вещь магазина без ссылки на каталог — кадр без происхождения,
    # и оставлять её в шкафу значит показать человеку вещь, про которую продукт больше ничего не
    # знает. Литерал в WHERE, а не enum-каст: значение остаётся в типе и после отката.
    op.execute("DELETE FROM wardrobe_items WHERE source_type = 'SHOP_PRODUCT'")
    op.drop_index("uq_wardrobe_user_shop_product", table_name="wardrobe_items")
    op.drop_index("ix_wardrobe_items_shop_product_id", table_name="wardrobe_items")
    op.drop_column("wardrobe_items", "shop_product_id")
