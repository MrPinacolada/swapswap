"""Мода: статус источника «идёт сбор» (спека tg-autopost §17, D-181).

Владелец 09.10 запустил первый сбор руками: Wordstat уже отписался, а DataForSEO, который идёт
вторым и пишет итог только в конце прохода, минутами висел «ждёт сбора». Источник теперь ставит
`running` в момент старта; ограничение на статус расширяется.

Revision ID: f3a8c1d5e7b2
Revises: e9d1f4a7c2b8
Create Date: 2026-10-09
"""

from __future__ import annotations

from alembic import op

revision = "f3a8c1d5e7b2"
down_revision = "e9d1f4a7c2b8"
branch_labels = None
depends_on = None

_NAME = "ck_fashion_source_runs_status"


def upgrade() -> None:
    op.drop_constraint(_NAME, "fashion_source_runs", type_="check")
    op.create_check_constraint(
        _NAME,
        "fashion_source_runs",
        "status IN ('ok', 'error', 'no_key', 'disabled', 'running')",
    )


def downgrade() -> None:
    op.execute("UPDATE fashion_source_runs SET status = 'error' WHERE status = 'running'")
    op.drop_constraint(_NAME, "fashion_source_runs", type_="check")
    op.create_check_constraint(
        _NAME,
        "fashion_source_runs",
        "status IN ('ok', 'error', 'no_key', 'disabled')",
    )
