"""D-86: посевные («сервисные») аккаунты — флаг, пауза и запрет совмещения с модератором.

Зачем колонки. Владелец руками собирает вещи на выездном расхламлении и публикует их все с
одного аккаунта; в ленте это выглядит так, будто отдаёт один человек. Посевные аккаунты дают
разнообразие, оставаясь честными: `is_seed` ВИДЕН пользователю — приложение рисует по нему
пометку «сервисный профиль». Скрытую подмену личности завернули legal- и PM-гейты.

`seed_disabled_at` — пауза, а не удаление. Удаление (`deleted_at`) форсит открытые вещи в
REJECTED и оборвало бы договорённости с реальными людьми, которые уже ждут встречи.

CHECK-ограничение. Посевному аккаунту CRM выдаёт токен доступа; окажись он ещё и модератором,
этот токен открыл бы весь `/admin/*`. Инвариант держит база, а не аккуратность оператора.

Логина по SMS у посевного аккаунта нет by construction: телефон хранится как `seed:{slug}`,
а `normalize_phone` вырезает буквы и остаток не проходит E.164-проверку.

Revision ID: c4a7e51d09b3
Revises: b8d4e1f60a27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c4a7e51d09b3"
down_revision: str | None = "b8d4e1f60a27"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("users", sa.Column("seed_disabled_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_users_seed_not_moderator", "users", "NOT (is_seed AND is_moderator)"
    )
    # Посевных единицы на всю базу, но выбирают их постоянно (список в CRM, фильтр в аналитике).
    # Партиальный индекс: строк в нём столько же, сколько посевных аккаунтов, а не сколько юзеров.
    op.create_index("ix_users_seed", "users", ["id"], postgresql_where=sa.text("is_seed"))


def downgrade() -> None:
    op.drop_index("ix_users_seed", table_name="users")
    op.drop_constraint("ck_users_seed_not_moderator", "users", type_="check")
    op.drop_column("users", "seed_disabled_at")
    op.drop_column("users", "is_seed")
