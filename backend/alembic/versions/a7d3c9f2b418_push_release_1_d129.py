"""Пуши, релиз 1 (D-129): UNIQUE(token) вместо UNIQUE(user,platform), app_version,
согласие push_transborder на users + user_consents.

Почему уникальность токена меняется СЕЙЧАС, а не «после альфы»: `device_tokens` в проде пуста
(мобилка ни разу не запрашивала токен — заглушка `null` в registerForPush.ts), то есть строк
для миграции ноль. Дешевле уже не будет никогда. Подробности — в докстринге
`app/models/device_token.py`.

Дублей токена быть не может (таблица пуста), но на всякий случай перед созданием constraint'а
чистим возможные дубли, оставляя САМУЮ СВЕЖУЮ строку: именно она соответствует последнему
вошедшему на этом устройстве человеку.

Revision ID: a7d3c9f2b418
Revises: f3c8b1d27a54
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7d3c9f2b418"
down_revision = "f3c8b1d27a54"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ACCESS EXCLUSIVE на `users` берётся ниже (ADD COLUMN). Если в этот момент по таблице идёт
    # долгий запрос, миграция встанет в очередь и заблокирует ВСЕХ, кто пришёл после неё, — а
    # пришли туда все, `users` читается на каждом запросе. Лучше упасть за три секунды и
    # повторить, чем положить сервис на длину чужого запроса.
    op.execute("SET lock_timeout = '3s'")

    # 1. device_tokens: уникален ТОКЕН (иначе мёртвый токен нечем удалить — провайдер возвращает
    #    значение токена, а не user_id; и один токен мог висеть под двумя пользователями).
    op.execute(
        """
        DELETE FROM device_tokens a
        USING device_tokens b
        WHERE a.token = b.token
          AND (a.updated_at, a.id) < (b.updated_at, b.id)
        """
    )
    op.drop_constraint("uq_device_token_user_platform", "device_tokens", type_="unique")
    op.create_unique_constraint("uq_device_token_token", "device_tokens", ["token"])
    op.add_column("device_tokens", sa.Column("app_version", sa.String(20), nullable=True))

    # 2. Согласие на доставку через зарубежные сервисы — ОТДЕЛЬНОЕ от фото-галки (D-129).
    op.add_column(
        "users",
        sa.Column(
            "push_transborder_consent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "user_consents",
        sa.Column(
            "push_transborder", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )


def downgrade() -> None:
    op.drop_column("user_consents", "push_transborder")
    op.drop_column("users", "push_transborder_consent")
    op.drop_column("device_tokens", "app_version")
    op.drop_constraint("uq_device_token_token", "device_tokens", type_="unique")
    op.create_unique_constraint(
        "uq_device_token_user_platform", "device_tokens", ["user_id", "platform"]
    )
