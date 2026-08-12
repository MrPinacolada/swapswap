"""favorite_hint_seen — баннер «сердечко ≠ заявка» (gates 2026-08-12)

Колонка users.favorite_hint_seen_at: показан ли обучающий баннер после первого свайпа
вправо. Backfill: кто уже подавал заявку получателем (deals.receiver_id) — «видел»,
флоу они очевидно поняли; остальным (включая старых юзеров со свайпами, но без заявок)
баннер покажется на их следующем свайпе вправо.

Revision ID: b7d4e2f8a913
Revises: a1b2c3d4e5f6
Create Date: 2026-08-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d4e2f8a913"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("favorite_hint_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Именно receiver_id: юзер, который только ОТДАВАЛ (giver_id), сторону заявки не проходил,
    # и баннер ему всё ещё нужен (BA-gate edge case #9).
    op.execute(
        "UPDATE users SET favorite_hint_seen_at = now() "
        "WHERE EXISTS (SELECT 1 FROM deals WHERE deals.receiver_id = users.id)"
    )


def downgrade() -> None:
    op.drop_column("users", "favorite_hint_seen_at")
