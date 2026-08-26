"""look.mannequin — силуэт формы включается на КАЖДОМ образе отдельно (D-119)

Первая редакция сделала тумблер общей настройкой приложения: «как я смотрю на образы». Владелец
забраковал (2026-08-26): манекен — свойство самого образа, а не режим просмотра. Разница видна на
одном примере: у образа из платья силуэт помогает, у образа из одних аксессуаров мешает, и общая
настройка заставляет выбирать между ними одно на всё.

NOT NULL с дефолтом `true`: существующие образы обязаны выглядеть ровно так же, как выглядели до
этой правки, а «включён» — то, как они выглядят сейчас. Nullable здесь был бы третьим состоянием
без смысла: «не знаем, показывать ли силуэт» не бывает.

Revision ID: e4b8c17d3f92
Revises: d7f1c4a90b26
Create Date: 2026-08-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4b8c17d3f92"
down_revision = "d7f1c4a90b26"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "looks",
        sa.Column("mannequin", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("looks", "mannequin")
