"""looks.shown_at / looks.shown_as — снимок подписи, которую увидел человек

Разбор образов дня в CRM (owner 2026-09-04). Подпись под кадром пересчитывается по ТЕКУЩЕЙ погоде,
а снимок погоды живёт в Валки час и никуда не пишется, — значит через день восстановить, что
стояло под кадром, нечем. Колонки хранят это одним снимком на первой выдаче.

Бэкфилла нет и быть не может: у образов, показанных до миграции, той погоды уже не существует.
`NULL` здесь — честное «не знаем», и CRM обязана показывать его именно так, а не подставлять
сегодняшний пересчёт.

Revision ID: a5c9e2b74f10
Revises: d3f7a1c95b28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a5c9e2b74f10"
down_revision: str | None = "d3f7a1c95b28"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("looks", sa.Column("shown_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("looks", sa.Column("shown_as", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("looks", "shown_as")
    op.drop_column("looks", "shown_at")
