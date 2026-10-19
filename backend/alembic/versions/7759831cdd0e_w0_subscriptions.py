"""SWAP 2.0, волна 0 (m4): каркас подписок Basic / Pro и их платежей.

Спека §1.2, 05-subscription.md v5.3. Схема достаточна для волны 6 без изменений (BA 19.10):
даунгрейд со следующего периода, ретраи `past_due`, grace, отмена в конце периода, согласие на
автосписание с хэшем документа. Платежи продлений и частичные возвраты — своя таблица, не
`payments` (D-55). `payment_method_id` — токен рекуррента, наружу не отдаётся.

Откат: обе таблицы снимаются (до волны 6 в них пусто).

Revision ID: 7759831cdd0e
Revises: 1ae9796429c7
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7759831cdd0e"
down_revision = "1ae9796429c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan", sa.String(8), nullable=False),
        sa.Column("plan_next", sa.String(8)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True)),
        sa.Column("period_end", sa.DateTime(timezone=True)),
        sa.Column("budget_period_key", sa.String(10)),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_reason", sa.String(16)),
        sa.Column("retry_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True)),
        sa.Column("grace_until", sa.DateTime(timezone=True)),
        sa.Column("amount_kop", sa.Integer()),
        sa.Column("channel", sa.String(8)),
        sa.Column("provider", sa.String(16), nullable=False, server_default="yookassa"),
        sa.Column("payment_method_id", sa.String(64)),
        sa.Column("autopay_consent_at", sa.DateTime(timezone=True)),
        sa.Column("autopay_doc_hash", sa.String(64)),
        sa.Column("external_id", sa.String(64), unique=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("plan IN ('basic', 'pro')", name="ck_subscriptions_plan"),
        sa.CheckConstraint(
            "plan_next IS NULL OR plan_next IN ('basic', 'pro')",
            name="ck_subscriptions_plan_next",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'past_due', 'cancelled', 'expired')",
            name="ck_subscriptions_status",
        ),
    )
    op.create_index(
        "uq_subscription_live_user",
        "subscriptions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'active', 'past_due')"),
    )
    op.create_index("ix_subscriptions_user", "subscriptions", ["user_id"])
    op.create_table(
        "subscription_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "subscription_id",
            sa.BigInteger(),
            sa.ForeignKey("subscriptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("period_start", sa.DateTime(timezone=True)),
        sa.Column("period_end", sa.DateTime(timezone=True)),
        sa.Column("amount_kop", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("yookassa_id", sa.String(64), unique=True),
        sa.Column("receipt_id", sa.String(64)),
        sa.Column("refunded_kop", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_subscription_payments_sub", "subscription_payments", ["subscription_id"])


def downgrade() -> None:
    op.drop_table("subscription_payments")
    op.drop_table("subscriptions")
