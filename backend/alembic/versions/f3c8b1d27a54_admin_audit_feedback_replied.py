"""admin_audit_action += FEEDBACK_REPLIED

Отдельной миграцией, а не правкой предыдущей: применённая миграция повторно не выполняется, и
дописка в неё осталась бы мёртвой (прецеденты b2d4f6081c37, c3e5a7192d48).

ADD VALUE допустим внутри транзакции на PG12+; значение в этой же миграции не используется,
поэтому отдельный autocommit-блок не нужен.

Revision ID: f3c8b1d27a54
Revises: d1f4a8c2e9b7
"""

from __future__ import annotations

from alembic import op

revision = "f3c8b1d27a54"
down_revision = "d1f4a8c2e9b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'FEEDBACK_REPLIED'")


def downgrade() -> None:
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живом журнале опаснее, чем оставить лишнее значение (D-112: откат — через бэкап).
    pass
