"""Сохранённые одиночные примерки + флаг идемпотентности возврата (аудит 2.4 / 2.9)

tryon_results: результат одиночной примерки жил только в presigned-ссылке ответа — не доехал
ответ, протухла ссылка, закрыт экран → оплаченная единица списана, картинка недостижима.
looks.tryon_charge_refunded: ретрай ARQ-задачи возвращал бесплатную квоту второй раз.

Revision ID: b7d2f61c084e
Revises: a4c91e73b8d2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b7d2f61c084e"
down_revision = "a4c91e73b8d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tryon_results",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Вещь могли удалить или отдать — результат от этого не перестаёт быть результатом.
        sa.Column(
            "item_id", sa.BigInteger(), sa.ForeignKey("items.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("result_key", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_tryon_results_user_created", "tryon_results", ["user_id", "created_at"])
    op.add_column(
        "looks",
        sa.Column(
            "tryon_charge_refunded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("looks", "tryon_charge_refunded")
    op.drop_index("ix_tryon_results_user_created", table_name="tryon_results")
    op.drop_table("tryon_results")
