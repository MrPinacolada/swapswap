"""request_hint_seen — «Корешок»: подавал ли человек заявку «Хочу забрать» (2026-09-03)

Колонка users.request_hint_seen_at. Зеркало favorite_hint_seen_at (b7d4e2f8a913), но ставит
её СЕРВЕР в deal_service.request() на первой успешной заявке — эндпоинта нет. Клиент по
флагу выбирает подсказку на корешке: развёрнутую в первый раз, короткую дальше.

Backfill: у кого есть сделка ПОЛУЧАТЕЛЕМ (deals.receiver_id, любой статус — отменённая
заявка тоже была заявкой) — «видел», флоу им объяснять не надо. Кто только отдавал
(giver_id) — не подходил, подсказка нужна.

Revision ID: d3f7a1c95b28
Revises: c7a4e9b21f36
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3f7a1c95b28"
down_revision: str | None = "c7a4e9b21f36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("request_hint_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "UPDATE users SET request_hint_seen_at = now() "
        "WHERE EXISTS (SELECT 1 FROM deals WHERE deals.receiver_id = users.id)"
    )


def downgrade() -> None:
    op.drop_column("users", "request_hint_seen_at")
