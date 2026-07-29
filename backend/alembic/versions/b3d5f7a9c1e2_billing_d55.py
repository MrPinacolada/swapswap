"""D-55 PR-B1: биллинг примерок — payments + tryon_credits, бэкфилл, drop users.tryon_used.

Бэкфилл поглощает lifetime-счётчик D-57: каждому существующему юзеру welcome-грант (+10,
ключ welcome:{id} — тот же, что у ленивого гранта в billing_service, второго гранта не
будет), уже потраченное — одной агрегатной строкой SPEND −tryon_used (аудит попыток
жил в analytics, в журнале хватает суммы).

Revision ID: b3d5f7a9c1e2
Revises: a2f4c6b8d1e3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b3d5f7a9c1e2"
down_revision: str | None = "a2f4c6b8d1e3"
branch_labels = None
depends_on = None

# = Settings.tryon_welcome_credits на момент миграции (альфа, D-55 PM-гейт). Литерал сознательно:
# миграция не должна зависеть от рантайм-конфига.
_WELCOME = 10

payment_status = sa.Enum("PENDING", "SUCCEEDED", "CANCELED", name="payment_status")
tryon_credit_type = sa.Enum(
    "WELCOME_GRANT",
    "PURCHASE",
    "BOT_BONUS",
    "SPEND",
    "SPEND_REVERT",
    "REFUND_CLAWBACK",
    "ADMIN_ADJUST",
    name="tryon_credit_type",
)


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("product_key", sa.String(32), nullable=False),
        sa.Column("amount_rub", sa.Integer(), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("status", payment_status, nullable=False, server_default="PENDING"),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("yookassa_id", sa.String(64), nullable=True, unique=True),
        sa.Column("confirmation_url", sa.String(500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_payments_user_id", "payments", ["user_id"])

    op.create_table(
        "tryon_credits",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", tryon_credit_type, nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column(
            "related_payment_id",
            sa.String(36),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(120), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_tryon_credits_user_id", "tryon_credits", ["user_id"])
    op.create_index("ix_tryon_credits_user_created", "tryon_credits", ["user_id", "created_at"])

    # Бэкфилл: welcome-грант всем + агрегатное списание уже потраченного (tryon_used ≤ 10 by gate).
    op.execute(
        "INSERT INTO tryon_credits (user_id, type, amount, idempotency_key) "
        f"SELECT id, 'WELCOME_GRANT', {_WELCOME}, 'welcome:' || id FROM users"
    )
    op.execute(
        "INSERT INTO tryon_credits (user_id, type, amount, idempotency_key) "
        "SELECT id, 'SPEND', -tryon_used, 'spend:backfill:' || id "
        "FROM users WHERE tryon_used > 0"
    )
    op.drop_column("users", "tryon_used")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column("tryon_used", sa.Integer(), nullable=False, server_default="0"),
    )
    # Восстановление счётчика из журнала: чистые списания (SPEND − реверты), кап на welcome.
    op.execute(
        "UPDATE users SET tryon_used = LEAST("
        f"{_WELCOME}, GREATEST(0, COALESCE((SELECT -SUM(amount) FROM tryon_credits tc "
        "WHERE tc.user_id = users.id AND tc.type IN ('SPEND', 'SPEND_REVERT')), 0)))"
    )
    op.drop_index("ix_tryon_credits_user_created", table_name="tryon_credits")
    op.drop_index("ix_tryon_credits_user_id", table_name="tryon_credits")
    op.drop_table("tryon_credits")
    op.drop_index("ix_payments_user_id", table_name="payments")
    op.drop_table("payments")
    tryon_credit_type.drop(op.get_bind(), checkfirst=True)
    payment_status.drop(op.get_bind(), checkfirst=True)
