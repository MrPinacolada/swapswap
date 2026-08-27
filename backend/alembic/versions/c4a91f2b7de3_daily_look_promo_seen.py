"""daily_look_promo_seen — разовый анонс образа дня тем, у кого пустой шкаф (D-125)

Колонка users.daily_look_promo_seen_at: показывали ли человеку полноэкранный анонс «в гардеробе
собирается образ на день». Ровно один раз за жизнь аккаунта, и только тому, у кого в гардеробе
НОЛЬ вещей — про условия и про то, почему оба гейта были против, см. D-125.

Бэкфилл не нужен, и это не забывчивость. Признак показа считается вместе с «шкаф пуст»: у кого
вещи уже есть, тот анонса не увидит независимо от колонки, поэтому проставлять её задним числом
нечему и незачем. NULL у всех — рабочее стартовое состояние.

Revision ID: c4a91f2b7de3
Revises: b5d3e0f81c72
Create Date: 2026-08-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4a91f2b7de3"
down_revision: str | None = "b5d3e0f81c72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("daily_look_promo_seen_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "daily_look_promo_seen_at")
