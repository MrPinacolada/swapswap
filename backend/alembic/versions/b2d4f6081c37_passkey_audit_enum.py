"""admin_audit_action += PASSKEY_DISABLED

Отдельной миграцией, а не правкой предыдущей: та уже применена на проде, а применённая миграция
повторно не выполняется — правка в ней осталась бы мёртвой. Именно так этот баг и пережил первый
«фикс»: код с новым значением ехал, тип в базе оставался старым, и панель падала на
`invalid input value for enum admin_audit_action: "PASSKEY_DISABLED"`.

ADD VALUE допустим внутри транзакции на PG12+; значение в этой же миграции не используется,
поэтому отдельный autocommit-блок не нужен (тот же приём, что в a4c91e73b8d2).

Revision ID: b2d4f6081c37
Revises: f1a7c30b95de
"""

from __future__ import annotations

from alembic import op

revision = "b2d4f6081c37"
down_revision = "f1a7c30b95de"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'PASSKEY_DISABLED'")


def downgrade() -> None:
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живом журнале опаснее, чем оставить лишнее значение. Откат миграций у нас и так не
    # поддерживается (D-112, путь восстановления — бэкап).
    pass
