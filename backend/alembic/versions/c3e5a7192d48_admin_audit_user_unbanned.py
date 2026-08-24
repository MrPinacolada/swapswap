"""admin_audit_action += USER_UNBANNED

Отдельной миграцией, а не правкой предыдущей: применённая миграция повторно не выполняется, и
дописка в неё осталась бы мёртвой (на этом уже горели — см. b2d4f6081c37).

ADD VALUE допустим внутри транзакции на PG12+; значение в этой же миграции не используется,
поэтому отдельный autocommit-блок не нужен.

Revision ID: c3e5a7192d48
Revises: b2d4f6081c37
"""

from __future__ import annotations

from alembic import op

revision = "c3e5a7192d48"
down_revision = "b2d4f6081c37"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'USER_UNBANNED'")


def downgrade() -> None:
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живом журнале опаснее, чем оставить лишнее значение (D-112: откат — через бэкап).
    pass
