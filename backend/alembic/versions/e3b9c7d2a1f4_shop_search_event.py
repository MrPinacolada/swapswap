"""Событие запроса в журнале решений Shop (поиск 02.10, `04-architecture.md` §6): исход
`SEARCH` у `shop_interaction_outcome`, оси запроса (`search_axes`) и список осей, зафиксированных
запросом при решении (`scope_fixed`, правило против петли).

Аддитивная. `ADD VALUE IF NOT EXISTS` идемпотентен и допустим в транзакции на PG12+, пока новое
значение в той же транзакции не используется; откат enum'а Postgres не умеет, как у соседних
миграций.

Revision ID: e3b9c7d2a1f4
Revises: d8f1a2c4b7e9
Create Date: 2026-10-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e3b9c7d2a1f4"
down_revision = "d8f1a2c4b7e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE shop_interaction_outcome ADD VALUE IF NOT EXISTS 'SEARCH'")
    op.add_column(
        "shop_interactions",
        sa.Column("search_axes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "shop_interactions",
        sa.Column("scope_fixed", postgresql.ARRAY(sa.String(16)), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("shop_interactions", "scope_fixed")
    op.drop_column("shop_interactions", "search_axes")
