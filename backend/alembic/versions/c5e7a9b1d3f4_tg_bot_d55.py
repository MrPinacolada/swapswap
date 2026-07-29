"""D-55 PR-B2 / D-65 FR-2: Telegram-бот — telegram_links + tg_bonus_chats + consent-цель.

users.telegram_consent — fast-gate выдачи link-токена; user_consents.telegram — append-only
аудит цели (server_default false: старые строки читаются как «нет согласия», без бэкфилла).

Revision ID: c5e7a9b1d3f4
Revises: b3d5f7a9c1e2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c5e7a9b1d3f4"
down_revision: str | None = "b3d5f7a9c1e2"
branch_labels = None
depends_on = None

telegram_link_state = sa.Enum("ACTIVE", "DISABLED", "BLOCKED", name="telegram_link_state")


def upgrade() -> None:
    op.create_table(
        "telegram_links",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=True, unique=True),
        sa.Column("state", telegram_link_state, nullable=False, server_default="ACTIVE"),
        sa.Column(
            "linked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "tg_bonus_chats",
        sa.Column("chat_id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column(
        "users",
        sa.Column("telegram_consent", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "user_consents",
        sa.Column("telegram", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("user_consents", "telegram")
    op.drop_column("users", "telegram_consent")
    op.drop_table("tg_bonus_chats")
    op.drop_table("telegram_links")
    telegram_link_state.drop(op.get_bind(), checkfirst=True)
