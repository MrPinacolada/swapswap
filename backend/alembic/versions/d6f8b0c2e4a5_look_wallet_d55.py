"""D-55 амендмент: кошелёк LOOK — пакеты примерок ОБРАЗА отдельным балансом.

Owner 2026-07-29: «примерки и луки — две разные схемы, не связывать балансы». Один журнал,
колонка wallet (TRYON|LOOK); существующие строки — TRYON (server_default). Бесплатный 1 лук
остаётся счётчиком users.wardrobe_tryon_used (не в ledger — как промо-механика D-66).

Revision ID: d6f8b0c2e4a5
Revises: c5e7a9b1d3f4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d6f8b0c2e4a5"
down_revision: str | None = "c5e7a9b1d3f4"
branch_labels = None
depends_on = None

credit_wallet = sa.Enum("TRYON", "LOOK", name="credit_wallet")


def upgrade() -> None:
    credit_wallet.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "tryon_credits",
        sa.Column("wallet", credit_wallet, nullable=False, server_default="TRYON"),
    )
    op.create_index("ix_tryon_credits_user_wallet", "tryon_credits", ["user_id", "wallet"])


def downgrade() -> None:
    op.drop_index("ix_tryon_credits_user_wallet", table_name="tryon_credits")
    op.drop_column("tryon_credits", "wallet")
    credit_wallet.drop(op.get_bind(), checkfirst=True)
