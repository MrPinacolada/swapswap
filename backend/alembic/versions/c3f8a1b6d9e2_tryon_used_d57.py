"""D-57: бесплатные примерки — единый lifetime-счётчик на юзера (НЕ суточный).

users.tryon_used — сколько бесплатных примерок потрачено за всю жизнь аккаунта; лимит задаёт
env TRYON_FREE_LIFETIME. Заменяет суточный Valkey-счётчик (тот обнулялся каждые сутки и жил бы
до первого рестарта Valkey). Поглотится ledger'ом TryonCredit в D-55 (PR-B1).

Revision ID: c3f8a1b6d9e2
Revises: b7e2d4a9c1f3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3f8a1b6d9e2"
down_revision: str | None = "b7e2d4a9c1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("tryon_used", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("users", "tryon_used")
