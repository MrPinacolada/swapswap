"""shop_stores: широкий логотип магазина у нас в S3 (D-0.45)

Логотип из партнёрской сети (`logo_url`) — это то, что магазин загрузил в кабинет сети: у Ostin
знак сидит в SVG с огромными полями, у Finn Flare вордмарк 1600×188. Наружу как есть он не
годится. Теперь: `logo_wide_key` — из логотипа сети автоматически при снятии (поля срезаны,
вписан в 240×80 pt) для шапки экрана магазина, `logo_wide_src` — из какого адреса сделан.
Курируемый знак для карточки (амендмент 2 от 22.09) снят до выката: на карточке магазин —
строка бренда, без логотипа.

Обе NULL у существующих строк: заполняет следующее снятие магазина.

Revision ID: f4b8c2d91e67
Revises: e3a7b91c5d48
Create Date: 2026-09-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f4b8c2d91e67"
down_revision = "e3a7b91c5d48"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shop_stores", sa.Column("logo_wide_key", sa.String(500), nullable=True))
    op.add_column("shop_stores", sa.Column("logo_wide_src", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("shop_stores", "logo_wide_src")
    op.drop_column("shop_stores", "logo_wide_key")
