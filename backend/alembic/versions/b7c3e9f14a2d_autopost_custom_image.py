"""Своя картинка у поста автопостинга (спека tg-autopost §15).

Отдельная ревизия поверх `d4e7f1a9b2c6` (та могла примениться на проде и деве, а применённую
ревизию Alembic второй раз не исполняет).

1. `autopost_posts.custom_image_key` String(300), nullable: картинка модератора из CRM
   (`tgpost/posts/<uuid>.jpg`, публичный префикс), которая уходит в канал ВМЕСТО собранного
   креатива. `image_key` остаётся собранным креативом: «Вернуть собранный» просто обнуляет эту
   колонку, без перерисовки. NULL — своей картинки нет.
2. Значение аудита `AUTOPOST_POST_IMAGE` (`reason` = `custom` / `restore`). При откате остаётся,
   как прочие.

Revision ID: b7c3e9f14a2d
Revises: d4e7f1a9b2c6
Create Date: 2026-10-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b7c3e9f14a2d"
down_revision = "d4e7f1a9b2c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'AUTOPOST_POST_IMAGE'")
    op.add_column("autopost_posts", sa.Column("custom_image_key", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("autopost_posts", "custom_image_key")
