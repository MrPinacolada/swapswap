"""Номер прохода модерации — защита от применения вердикта к чужим фото.

Единственным признаком «это всё ещё мой предмет» был статус PENDING. Но PENDING — состояние, а
не токен: второй заход в него неотличим от первого. Две правки фото подряд дают две задачи;
первая возвращается с вердиктом по СТАРЫМ фото и применяет его к строке с новыми — цена,
состояние и качество кадра оказываются посчитаны по снимкам, которых на вещи уже нет. Вторая
задача при этом выходит молча, потому что статус уже не PENDING. Итог: новые фото не проверял
никто, а вещь висит в ленте с чужим вердиктом.

`moderation_epoch` растёт на каждом входе в PENDING (`item_service._stamp_pending`), а вердикт
сверяет его под локом и выбрасывается при расхождении. Секундного `pending_since` для этого
мало: две правки в одну секунду дают одинаковый штамп.

Дефолт 0 для существующих строк безопасен: у вещей, которые прямо сейчас на модерации, вердикт
сверится с тем же нулём, что прочитал на входе.

Revision ID: a71f2c9db480
Revises: f3c81b06de24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a71f2c9db480"
down_revision = "f3c81b06de24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "items",
        sa.Column("moderation_epoch", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    op.drop_column("items", "moderation_epoch")
