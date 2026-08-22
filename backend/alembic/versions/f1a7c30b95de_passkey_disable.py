"""admin_passkeys.disabled_at — выключатель ключа вместо удаления

Пасскей это ВТОРОЙ фактор, и гейт входа смотрит на наличие ключей. Первый заведённый ключ
запирал вход на всех устройствах, где его нет. Выключатель возвращает вход по паролю осознанно
и обратимо; удаление для этого не годится — удалённый ключ не вернуть.

Revision ID: f1a7c30b95de
Revises: e4b2c9d71a83
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1a7c30b95de"
down_revision = "e4b2c9d71a83"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `AdminAuditAction` — enum-ТИП в самой базе, а не просто питоновский Enum. Первая редакция
    # этой миграции добавила только колонку, и прод падал на первом же выключении ключа:
    # `invalid input value for enum admin_audit_action: "PASSKEY_DISABLED"`. Тесты этого поймать
    # не могли — тестовая схема создаётся из моделей заново, и тип там рождается уже со всеми
    # значениями; на проде он живёт с прошлой миграции.
    #
    # ADD VALUE допустим внутри транзакции на PG12+; значение в этой же миграции не используется,
    # поэтому отдельный autocommit-блок не нужен (тот же приём, что в a4c91e73b8d2).
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'PASSKEY_DISABLED'")
    op.add_column(
        "admin_passkeys",
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    # Значение из enum-типа PostgreSQL удалить нельзя — только пересоздавать тип целиком, что на
    # живой таблице журнала опаснее, чем оставить лишнее значение. Оставляем: оно безвредно, а
    # откат миграций у нас и так не поддерживается (D-112, путь восстановления — бэкап).
    op.drop_column("admin_passkeys", "disabled_at")
