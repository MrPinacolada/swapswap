"""SWAP 2.0, волна 0 (m10): стиль-профиль человека.

Спека §1.2, README §24. Ответы анкеты «Стиля» и собранный профиль (палитра, силуэты,
настроение, «не предлагаю», животное, слова, коллаж). Отдельно от `moodboard_applications`
(анкета лендинга, анонимная по cookie) — ту не трогаем.

Откат: таблица снимается.

Revision ID: 6345be7e7fb9
Revises: 55952d2d64b0
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "6345be7e7fb9"
down_revision = "55952d2d64b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "style_profiles",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("answers", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("palette", JSONB()),
        sa.Column("silhouettes", JSONB()),
        sa.Column("moods", JSONB()),
        sa.Column("avoid", JSONB()),
        sa.Column("animal", sa.String(24)),
        sa.Column("words", JSONB()),
        sa.Column("collage_key", sa.String(128)),
        sa.Column("built_at", sa.DateTime(timezone=True)),
        sa.Column("rebuilt_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("style_profiles")
