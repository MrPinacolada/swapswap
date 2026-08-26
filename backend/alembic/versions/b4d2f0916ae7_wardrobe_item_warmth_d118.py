"""D-118: wardrobe_items.warmth — утепление вещи (второй уровень атрибутов)

Написана РУКАМИ, не autogenerate. Автогенерация в этом проекте регулярно предлагает снести
посторонние индексы (в прошлый раз — восемь, включая UNIQUE `uq_ops_notify_targets_chat/user`,
что открыло бы дубли на проде). Здесь ровно два действия: тип и колонка.

Колонка NULLABLE и без server_default намеренно. NULL = «тепло неизвестно», и это рабочее
значение, а не незаполненность: такая вещь считается погодной шкалой по кривой ГРУППЫ — ровно
так, как считалась до D-118. Проставить всем `MID` дефолтом значило бы объявить, что мы знаем
про каждую старую вещь то, чего не знаем.

Revision ID: b4d2f0916ae7
Revises: 7c2e9d4a5b13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b4d2f0916ae7"
down_revision = "7c2e9d4a5b13"
branch_labels = None
depends_on = None

_WARMTH = sa.Enum("LIGHT", "MID", "WARM", name="wardrobe_warmth")


def upgrade() -> None:
    _WARMTH.create(op.get_bind(), checkfirst=True)
    op.add_column("wardrobe_items", sa.Column("warmth", _WARMTH, nullable=True))


def downgrade() -> None:
    op.drop_column("wardrobe_items", "warmth")
    _WARMTH.drop(op.get_bind(), checkfirst=True)
