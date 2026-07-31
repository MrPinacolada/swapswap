"""Возвраты платежей: статус REFUNDED + накопительные счётчики возврата (аудит 2.1)

До этой миграции возврат денег не имел представления в БД вообще: тип REFUND_CLAWBACK был
объявлен в enum'е и не писался ни одной строкой, а PaymentStatus заканчивался на SUCCEEDED.
Возврат в кабинете ЮKassa оставлял пользователю весь пакет примерок.

Revision ID: a4c91e73b8d2
Revises: d6f8b0c2e4a5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a4c91e73b8d2"
down_revision = "d6f8b0c2e4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE допустим внутри транзакции на PG12+; значение не используется в этой же
    # миграции, поэтому отдельный autocommit-блок не нужен (тот же приём, что в d7a3f4b1c2e8).
    op.execute("ALTER TYPE payment_status ADD VALUE IF NOT EXISTS 'REFUNDED'")
    op.add_column(
        "payments",
        sa.Column("refunded_rub", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "payments",
        sa.Column("refunded_credits", sa.Integer(), nullable=False, server_default="0"),
    )
    # Крон-сверка (аудит 2.2) ходит по «PENDING с yookassa_id старше N минут» на каждом прогоне.
    op.create_index(
        "ix_payments_status_created",
        "payments",
        ["status", "created_at"],
        postgresql_where=sa.text("yookassa_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_payments_status_created", table_name="payments")
    op.drop_column("payments", "refunded_credits")
    op.drop_column("payments", "refunded_rub")
    # Значение enum'а не снимаем: DROP VALUE в PostgreSQL не существует, а пересоздание типа
    # под живыми строками опаснее оставленного лишнего значения.
