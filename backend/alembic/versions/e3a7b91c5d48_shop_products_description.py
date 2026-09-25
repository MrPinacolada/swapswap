"""shop_products.description — описание товара для экрана товара (D-0.36, фид Love Republic)

Из четырёх подключённых каталогов настоящее описание товара отдаёт один: у Love Republic оно
есть у всех 2 417 офферов и это список свойств вещи («Кружево гипюр», «Длина миди»), а не
рекламный текст. Параметров (состав, сезон) у этого магазина нет вовсе, поэтому без колонки
блок под фото на экране товара у него остался бы пустым.

У остальных магазинов колонка NULL: `<description>` у них либо пусто, либо одна болванка на весь
каталог — решает коннектор (`StoreConnector.description_of`), а не сеть.

Revision ID: e3a7b91c5d48
Revises: d1f4a6c83b92
Create Date: 2026-09-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e3a7b91c5d48"
down_revision = "d1f4a6c83b92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shop_products", sa.Column("description", sa.String(2000), nullable=True))


def downgrade() -> None:
    op.drop_column("shop_products", "description")
