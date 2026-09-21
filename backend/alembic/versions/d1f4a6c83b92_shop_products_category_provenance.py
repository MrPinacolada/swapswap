"""shop_products: след происхождения категории и причина исключения (QA 21.09, дефекты 2 и 8)

`category_from_title` — атомик карточки пришёл из слова названия, а не из узла фида: решение
модератора по узлу такие карточки не переклеивает (у Zarina в одном узле юбки, куртки и джинсы).
`exclusion_reason` — почему карточка погашена (D-0.35): без неё включение магазина и решение по
узлу оживляли бельё и носки до ближайшего ночного снятия.

Обе колонки пишет снятие фида; дефолты не трогают существующие строки (каталога на проде ещё
нет — `SHOP_FEED_ENABLED` выключен).

Revision ID: d1f4a6c83b92
Revises: c9e4a2b17d05
Create Date: 2026-09-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d1f4a6c83b92"
down_revision = "c9e4a2b17d05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shop_products",
        sa.Column(
            "category_from_title",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("shop_products", sa.Column("exclusion_reason", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("shop_products", "exclusion_reason")
    op.drop_column("shop_products", "category_from_title")
