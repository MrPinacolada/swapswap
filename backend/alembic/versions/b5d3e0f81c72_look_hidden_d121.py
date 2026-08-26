"""D-121: скрытие образа дня из ленты (soft-hide, не DELETE).

Владелец: «главное, чтобы юзер мог убрать из ленты образ, который сделал не он».

Почему колонка, а не удаление строки. Строки `looks` с `daily_on IS NOT NULL` — это не контент, а
РАБОЧАЯ ПАМЯТЬ подбора: `_recently_shown` и `_shown_combos` читают именно их за последние 14 дней,
чтобы не повторять вещи и составы. Жёсткое удаление стирает память вместе со строкой, и система
через несколько дней имеет полное право предложить ровно тот состав, который человек только что
отверг, — эффект, обратный смыслу просьбы (находка UX-гейта 2026-08-26, проверена по коду).

Nullable timestamptz, а не boolean: момент скрытия пригодится, когда понадобится отличить «скрыл
сегодня» от «скрыл две недели назад», а стоит он столько же. NULL — не скрыт, и это состояние всех
существующих строк, поэтому выкат ничего не двигает.
"""

from alembic import op
import sqlalchemy as sa

revision = "b5d3e0f81c72"
down_revision = "f1a6d2c8e470"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("looks", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("looks", "hidden_at")
