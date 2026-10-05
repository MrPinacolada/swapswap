"""Примерка товара магазина из ленты Shop (05.10): у сохранённого результата появляется ссылка на
товар (`tryon_results.shop_product_id`). У строки заполнено одно из двух: вещь Даром либо товар.

Аддитивная: колонка пустая у всех прежних строк, индекс частичный (строк с товаром меньшинство).
`ON DELETE SET NULL`, как у `item_id`: товар уходит из каталога, результат остаётся в учётной
записи человека (оферта п. 2.8/2.9).

Revision ID: a7c4e1f9b2d3
Revises: e3b9c7d2a1f4
Create Date: 2026-10-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7c4e1f9b2d3"
down_revision = "e3b9c7d2a1f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tryon_results",
        sa.Column("shop_product_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_tryon_results_shop_product_id",
        "tryon_results",
        "shop_products",
        ["shop_product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_tryon_results_shop_product",
        "tryon_results",
        ["shop_product_id"],
        postgresql_where=sa.text("shop_product_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_tryon_results_shop_product", table_name="tryon_results")
    op.drop_constraint("fk_tryon_results_shop_product_id", "tryon_results", type_="foreignkey")
    op.drop_column("tryon_results", "shop_product_id")
