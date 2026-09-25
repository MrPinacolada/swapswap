"""wardrobe_items.shop_frame_cropped — кадр товара срезан до рамки вещи (23.09).

Revision ID: eb73818ce9b9
Revises: e0f1a2b3c4d5
Create Date: 2026-09-23

Nullable boolean без дефолта: NULL у всех прежних строк и у вещей не из магазина («не знаем»),
как у `shop_frame_packshot`. Данных не трогает, блокировок не держит.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "eb73818ce9b9"
down_revision = "e0f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wardrobe_items", sa.Column("shop_frame_cropped", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("wardrobe_items", "shop_frame_cropped")
