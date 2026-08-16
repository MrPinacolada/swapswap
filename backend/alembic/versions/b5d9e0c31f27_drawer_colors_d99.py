"""wardrobe_drawer_prefs.drawer_colors — расцветка ящика комода (D-99).

Настройка комода уже живёт одной строкой на юзера (D-95, порядок ящиков) — расцветка ложится
туда же вторым JSON-полем, а не отдельной таблицей: это те же пользовательские предпочтения
раскладки, читаются и пишутся одним экраном.

server_default '{}' обязателен: строки существующих юзеров (у кого уже сохранён порядок ящиков)
иначе получили бы NULL в NOT NULL колонке.

Revision ID: b5d9e0c31f27
Revises: a3f8c2d91e06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b5d9e0c31f27"
down_revision = "a3f8c2d91e06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "wardrobe_drawer_prefs",
        sa.Column("drawer_colors", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("wardrobe_drawer_prefs", "drawer_colors")
