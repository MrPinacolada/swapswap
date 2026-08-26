"""Экран «образ дня готов»: признак показа + идемпотентная копия образа дня (D-120)

Две колонки, обе про одно: не показать человеку одно и то же дважды.

`users.daily_look_revealed_on` — дата, когда полноэкранный показ образа дня уже был. Дата, а не
булево: экран показывается не чаще раза в сутки, и «сегодня уже видел» — это сравнение с датой, а
не флаг, который надо кем-то сбрасывать. На сервере, а не на устройстве: переустановка и второй
телефон не должны давать второй показ того же дня.

`looks.src_look_id` — из какого образа дня сделана копия. Уникальность пары (владелец, источник)
делает сохранение идемпотентным: сейчас второй вызов создаёт ВТОРУЮ копию в лукбуке, а защита живёт
только в открытом экране и умирает при его переоткрытии. С новым экраном входов в эту дыру
становится два.

Ограничение частичное (`WHERE src_look_id IS NOT NULL`): обычные образы источника не имеют, и без
условия все они конфликтовали бы друг с другом по NULL в некоторых движках. В PostgreSQL NULL'ы в
уникальном индексе не конфликтуют и так, но частичный индекс ещё и меньше — он покрывает только
копии, а их единицы на фоне всех образов.

Revision ID: f1a6d2c8e470
Revises: e4b8c17d3f92
Create Date: 2026-08-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1a6d2c8e470"
down_revision = "e4b8c17d3f92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("daily_look_revealed_on", sa.Date(), nullable=True))
    op.add_column("looks", sa.Column("src_look_id", sa.BigInteger(), nullable=True))
    op.create_index(
        "uq_look_copy_source",
        "looks",
        ["user_id", "src_look_id"],
        unique=True,
        postgresql_where=sa.text("src_look_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_look_copy_source", table_name="looks")
    op.drop_column("looks", "src_look_id")
    op.drop_column("users", "daily_look_revealed_on")
