"""admin_audit_log — журнал привилегированных действий модератора (D-113).

Мотив (security review 2026-08-19, M-3): журнала не существовало вовсе. Коррекция баланса, бан,
takedown, снос посевного аккаунта оседали только в логе приложения, который Loki старит за 30 дней.
Вход в CRM — по ОБЩЕМУ паролю (D-49), поэтому различить двух операторов сегодня нечем в принципе.

Внешних ключей на цель действия НЕТ намеренно: строка обязана пережить удаление своей цели
(снесённый посевной аккаунт, удалённая вещь), иначе журнал теряет ровно самые интересные записи.
FK стоит только на `moderator_id`, и тот `SET NULL` — удаление учётки модератора не имеет права
стереть историю его решений.

Retention — 3 года (`admin_audit_retention_days`), по сроку исковой давности ст. 196 ГК РФ; гейт
legal-advisor 2026-08-20. При удалении аккаунта затронутого пользователя строка НЕ чистится:
у журнала своё основание обработки (ст. 6 ч. 1 п. 7), а деанонимизация происходит сама собой через
`pseudonymize_phones` (D-32).

Revision ID: e4b2c9d71a83
Revises: d1e7f3a05c48
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4b2c9d71a83"
down_revision = "d1e7f3a05c48"
branch_labels = None
depends_on = None

_ACTIONS = (
    "BILLING_ADJUST",
    "USER_BANNED",
    "ITEM_TAKEDOWN",
    "SEED_ACCOUNT_DELETED",
    "SEED_TOKEN_ISSUED",
    "NOTIFY_TARGET_DELETED",
    "CHAT_PHOTO_REMOVED",
)


def upgrade() -> None:
    op.create_table(
        "admin_audit_log",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("moderator_id", sa.BigInteger(), nullable=True),
        sa.Column("moderator_ip", sa.String(length=45), nullable=True),
        sa.Column(
            "action",
            sa.Enum(*_ACTIONS, name="admin_audit_action"),
            nullable=False,
        ),
        sa.Column("target_type", sa.String(length=32), nullable=True),
        sa.Column("target_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("amount", sa.BigInteger(), nullable=True),
        sa.Column("balance_before", sa.BigInteger(), nullable=True),
        sa.Column("balance_after", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["moderator_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_admin_audit_log_moderator_id", "admin_audit_log", ["moderator_id"])
    op.create_index("ix_audit_target", "admin_audit_log", ["target_type", "target_id", "created_at"])
    op.create_index("ix_audit_created", "admin_audit_log", ["created_at"])


def downgrade() -> None:
    # Тип сносим ЯВНО. Автогенерённый `downgrade` этого не делает, и именно так в проекте
    # накопились осиротевшие enum-типы, из-за которых полный откат заклинивает базу (D-112).
    # Сам откат у нас не поддерживается — но плодить ту же мину в новой миграции незачем.
    op.drop_index("ix_audit_created", table_name="admin_audit_log")
    op.drop_index("ix_audit_target", table_name="admin_audit_log")
    op.drop_index("ix_admin_audit_log_moderator_id", table_name="admin_audit_log")
    op.drop_table("admin_audit_log")
    sa.Enum(name="admin_audit_action").drop(op.get_bind(), checkfirst=True)
