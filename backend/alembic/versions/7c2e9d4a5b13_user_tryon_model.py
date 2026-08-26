"""users.tryon_model_key — модель для карточек образа дня (§3.3)

Один ключ и для своего фото, и для готовой фигуры: они лежат в одном хранилище, путь до картинки
один. Отличить их можно по префиксу (`models/` = готовая), поэтому отдельного флага нет — он был
бы вторым источником той же истины.

⚠️ Написано руками. `--autogenerate` на этой схеме предлагает снести посторонние индексы, включая
уникальные (см. шапку `3a91ab6d167e`).

Revision ID: 7c2e9d4a5b13
Revises: 3a91ab6d167e
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c2e9d4a5b13"
down_revision: str | None = "3a91ab6d167e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tryon_model_key", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "tryon_model_key")
