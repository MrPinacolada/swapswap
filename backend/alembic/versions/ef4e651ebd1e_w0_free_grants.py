"""SWAP 2.0, волна 0 (m11): маркер бесплатных грантов по HMAC номера.

Спека §3.5 (BA 19.10). Ключ — HMAC номера на ключе рефералки (как `referrals.phone_hmac`):
переживает удаление аккаунта и 30-дневную псевдонимизацию, поэтому перерегистрация не даёт
второй «новенькой». Тексты юр-доков о хранении — владелец, в конце 2.0.

Откат: таблица снимается.

Revision ID: ef4e651ebd1e
Revises: 6345be7e7fb9
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ef4e651ebd1e"
down_revision = "6345be7e7fb9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "free_grants",
        sa.Column("phone_hmac", sa.String(64), primary_key=True),
        sa.Column("granted", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("free_grants")
