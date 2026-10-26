"""user_name_cases_d48

Revision ID: f7eb991d27cd
Revises: c1d2e3f4a5b6
Create Date: 2026-07-08 12:27:50.733636
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = 'f7eb991d27cd'
down_revision: str | None = 'c1d2e3f4a5b6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # D-48: pre-computed падежи of the first name for warm copy («Написать Ане», «у Лены»).
    op.add_column('users', sa.Column('name_cases', postgresql.JSONB(), nullable=True))
    # Backfill existing users — decline what we can; ambiguous/foreign names stay NULL (nominative).
    # Модуль склонения ушёл вместе с Даром (25.10), а m20 дропает и саму колонку: без модуля
    # заполнение пропускаем — иначе цепочка не проходила на пустой базе (CI, новый стенд).
    try:
        from app.services.declension import decline_name  # type: ignore[import-not-found]
    except ImportError:
        return

    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, name FROM users WHERE name IS NOT NULL")).fetchall()
    for uid, name in rows:
        cases = decline_name(name)
        if cases:
            conn.execute(
                sa.text("UPDATE users SET name_cases = CAST(:c AS jsonb) WHERE id = :i"),
                {"c": json.dumps(cases, ensure_ascii=False), "i": uid},
            )


def downgrade() -> None:
    op.drop_column('users', 'name_cases')
