"""items += reactivated_at, feed_reset_at (feed-v2, аудит ленты 2026-09-25: L26, M5).

- `reactivated_at` — каждый вход вещи в ACTIVE (lifecycle-листенер). Живая колода вливает по
  нему вещи, вернувшиеся в ленту после отказа хозяйки или таймаута заявки (L26).
- `feed_reset_at` — точка отсчёта сигналов толпы после ручного одобрения модератором (M5):
  «мимо» и знаменатель решений считаются только после неё.

Обе колонки nullable без дефолта: добавление мгновенное, бэкфилл не нужен (NULL = «как раньше»).

Revision ID: 60e6fa623779
Revises: d69ad52e3a4b
Create Date: 2026-09-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "60e6fa623779"
down_revision = "d69ad52e3a4b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("items", sa.Column("reactivated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("items", sa.Column("feed_reset_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("items", "feed_reset_at")
    op.drop_column("items", "reactivated_at")
