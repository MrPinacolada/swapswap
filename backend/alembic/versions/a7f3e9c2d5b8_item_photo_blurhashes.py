"""items.photo_blurhashes — blurhash-плейсхолдеры карточек (D-64 perf).

Выровнены по индексу с photos; NULL = вещь залита до фичи (клиент просто без плейсхолдера).

Revision ID: a7f3e9c2d5b8
Revises: e6a1d4c8b3f7
Create Date: 2026-07-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7f3e9c2d5b8"
down_revision = "e6a1d4c8b3f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("photo_blurhashes", sa.ARRAY(sa.String()), nullable=True))


def downgrade() -> None:
    op.drop_column("items", "photo_blurhashes")
