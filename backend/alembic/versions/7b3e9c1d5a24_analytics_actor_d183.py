"""D-183: аналитика v2 — события привязаны к человеку псевдонимом.

1. `analytics_events`: колонки `actor_id` (HMAC user_id, 24 hex), `actor_kv` (версия ключа; 0 —
   привязку сняли), `episode_id`, `launch_id`, `schema_version`, `client_at` (время устройства,
   только в строке с человеком); частичный индекс
   (`actor_id`, `created_at`) по строкам с человеком. Колонки nullable без дефолта — на живой
   таблице это правка каталога, без перезаписи строк; индекс строится по пустой выборке.
2. `shop_out_clicks.created_at` огрубляется до часа (середина часа, HH:30 — см.
   `models/shop.coarse_hour`) у уже записанных строк — так же, как с этой версии пишутся новые
   (security 12.10: точное время клика сводилось с соседними журналами).
   Сверка с кабинетом Admitad идёт по дням и от этого не меняется. Необратимо: откат колонок
   точность не вернёт.

Revision ID: 7b3e9c1d5a24
Revises: c4e7a2d9b1f6
Create Date: 2026-10-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7b3e9c1d5a24"
down_revision = "c4e7a2d9b1f6"
branch_labels = None
depends_on = None

_TABLE = "analytics_events"
_INDEX = "ix_analytics_actor_created"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("actor_id", sa.String(length=24), nullable=True))
    op.add_column(_TABLE, sa.Column("actor_kv", sa.SmallInteger(), nullable=True))
    op.add_column(_TABLE, sa.Column("episode_id", sa.String(length=64), nullable=True))
    op.add_column(_TABLE, sa.Column("launch_id", sa.String(length=64), nullable=True))
    op.add_column(_TABLE, sa.Column("schema_version", sa.SmallInteger(), nullable=True))
    op.add_column(_TABLE, sa.Column("client_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        _INDEX,
        _TABLE,
        ["actor_id", "created_at"],
        postgresql_where=sa.text("actor_id IS NOT NULL"),
    )
    op.execute(
        "UPDATE shop_out_clicks "
        "SET created_at = date_trunc('hour', created_at) + interval '30 minutes' "
        "WHERE created_at <> date_trunc('hour', created_at) + interval '30 minutes'"
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_column(_TABLE, "client_at")
    op.drop_column(_TABLE, "schema_version")
    op.drop_column(_TABLE, "launch_id")
    op.drop_column(_TABLE, "episode_id")
    op.drop_column(_TABLE, "actor_kv")
    op.drop_column(_TABLE, "actor_id")
