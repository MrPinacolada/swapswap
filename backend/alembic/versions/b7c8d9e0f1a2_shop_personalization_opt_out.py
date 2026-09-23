"""users: выключатель «не подстраивать ленту магазинов под меня» (D-0.49, юрист §5 п.3)

Колонка-ствол фаз B и C алгоритма ленты Shop (21-feed-personalisation §3а). Default false:
основание обработки договорное (D-127), opt-in не нужен, выключатель — право отказаться.
Что происходит при true — в докстринге колонки `User.shop_personalization_opt_out`.

Revision ID: b7c8d9e0f1a2
Revises: d1f4a7c92b60
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b7c8d9e0f1a2"
down_revision = "d1f4a7c92b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "shop_personalization_opt_out",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "shop_personalization_opt_out")
