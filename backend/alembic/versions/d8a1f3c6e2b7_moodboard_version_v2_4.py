"""D-182: версия анкеты «Твой мудборд» (переход на анкету v2.4, 15.10).

`moodboard_applications.version`: уже записанные тестовые анкеты получают «2.2» (дефолт колонки),
новые пишет приложение как «2.4». Колонка с дефолтом-константой на Postgres 11+ — правка каталога,
без перезаписи строк.

Revision ID: d8a1f3c6e2b7
Revises: 7b3e9c1d5a24
Create Date: 2026-10-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d8a1f3c6e2b7"
down_revision = "7b3e9c1d5a24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "moodboard_applications",
        sa.Column("version", sa.String(8), nullable=False, server_default="2.2"),
    )


def downgrade() -> None:
    op.drop_column("moodboard_applications", "version")
