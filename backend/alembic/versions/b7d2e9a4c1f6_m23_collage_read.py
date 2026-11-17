"""m23: разбор коллажа в сборке мудборда (`mood_builds.collage_read`).

Спека `docs/research/audience-demand-2026-11-15/SPEC-3.md`, шаг 14 (C3). Вещи и палитра коллажа
из той же проверки Haiku, что решает, показывать ли коллаж: закрытые списки каталога, без полей о
человеке. По ним Нить отвечает первой во входе. Колонка nullable, без бэкфилла: старые коллажи
разбора не получат, Нить опирается на ответы анкеты.

Откат: колонка снимается.

Revision ID: b7d2e9a4c1f6
Revises: a3c8e1f52d94
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7d2e9a4c1f6"
down_revision = "a3c8e1f52d94"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mood_builds", sa.Column("collage_read", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("mood_builds", "collage_read")
