"""Коллаж вещей образа дня на одном холсте (спека tg-autopost §14): раскладка и сцена у поста.

Отдельная ревизия после `e2b7d4c91a53` (та могла примениться на проде и деве, а применённую
ревизию Alembic второй раз не исполняет).

1. `autopost_posts.layout` JSONB, nullable: `{"auto": bool, "items": [{product_id, dx, dy, scale,
   deg, z}]}` — дельты модератора поверх автораскладки (как `look_items.layout_*`). NULL — вещи
   руками не двигали, рисуется автораскладка.
2. `autopost_posts.scene_key` String(300), nullable: собранная сцена без шапки шаблона
   (`tgpost/scenes/<post_id>.png`, публичный префикс) — её показывает приложение на экране
   «Образ из канала».
3. Значение аудита `AUTOPOST_POST_LAYOUT` (раскладка из CRM). При откате остаётся, как прочие.

Revision ID: d4e7f1a9b2c6
Revises: e2b7d4c91a53
Create Date: 2026-10-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d4e7f1a9b2c6"
down_revision = "e2b7d4c91a53"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'AUTOPOST_POST_LAYOUT'")
    op.add_column(
        "autopost_posts",
        sa.Column("layout", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("autopost_posts", sa.Column("scene_key", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("autopost_posts", "scene_key")
    op.drop_column("autopost_posts", "layout")
