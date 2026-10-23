"""SWAP 2.0, волна 6 (m18): журнал оплаченных сроков доступа `access_periods`.

`24-wave6-spec.md` шаг 1: рекуррента нет (касса на НПД), Basic и Pro — оплата за 30 дней. Один
успешный платёж — ровно один период (`payment_id` UNIQUE), тариф = период, в который попадает
`now`. Каркас `subscriptions` волны 0 не трогаем: миграции до волны 7 только добавочные.

Аддитивно: новая таблица и два значения журнала аудита (ручной период); строки в старых таблицах
не меняются. Откат снимает таблицу.

Revision ID: f4c8d2a6b9e1
Revises: e3b7c5a9d1f6
Create Date: 2026-10-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f4c8d2a6b9e1"
down_revision = "e3b7c5a9d1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 5.4: ручной период и его отзыв — в журнал аудита (денежное: доступ без оплаты).
    for value in ("ACCESS_COMP_GRANTED", "ACCESS_COMP_REVOKED"):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")
    op.create_table(
        "access_periods",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "payment_id",
            sa.String(36),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
            unique=True,
        ),
        sa.Column("plan", sa.String(8), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at_original", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "converted_into_id",
            sa.BigInteger(),
            sa.ForeignKey("access_periods.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.String(10), nullable=True),
        sa.Column("ticket", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("plan IN ('basic', 'pro')", name="ck_access_periods_plan"),
        sa.CheckConstraint(
            "source IN ('payment', 'upgrade', 'comp')", name="ck_access_periods_source"
        ),
        sa.CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN ('refund', 'converted', 'manual')",
            name="ck_access_periods_revoke_reason",
        ),
        sa.CheckConstraint("ends_at >= starts_at", name="ck_access_periods_span"),
    )
    op.create_index("ix_access_periods_user_ends", "access_periods", ["user_id", "ends_at"])


def downgrade() -> None:
    # Значения enum журнала аудита не снимаем: из типа PostgreSQL их не удалить без пересоздания
    # (как в f3c8b1d27a54).
    op.drop_index("ix_access_periods_user_ends", table_name="access_periods")
    op.drop_table("access_periods")
