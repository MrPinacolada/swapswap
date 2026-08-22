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
    op.add_column(
        "admin_passkeys",
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("admin_passkeys", "disabled_at")
