"""D-88: ops_notify_targets — адресаты служебных уведомлений в Telegram

Revision ID: e7c2a1946f30
Revises: d5b81f4c72ae
Create Date: 2026-08-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e7c2a1946f30"
down_revision = "d5b81f4c72ae"
branch_labels = None
depends_on = None


def upgrade() -> None:
    kind = sa.Enum("MODERATOR", "CHAT", name="ops_notify_target_kind")
    kind.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "ops_notify_targets",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        # create_type=False: тип уже создан строкой выше. Без этого SQLAlchemy пытается создать
        # его повторно внутри CREATE TABLE и падает на DuplicateObject.
        sa.Column(
            "kind",
            postgresql.ENUM("MODERATOR", "CHAT", name="ops_notify_target_kind", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=200), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_ops_notify_targets_user_id", "ops_notify_targets", ["user_id"])
    # Один человек — одна цель: два раза добавленный модератор давал бы дубль каждого сообщения.
    op.create_index(
        "uq_ops_notify_targets_user",
        "ops_notify_targets",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index(
        "uq_ops_notify_targets_chat",
        "ops_notify_targets",
        ["chat_id"],
        unique=True,
        postgresql_where=sa.text("chat_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_ops_notify_targets_chat", table_name="ops_notify_targets")
    op.drop_index("uq_ops_notify_targets_user", table_name="ops_notify_targets")
    op.drop_index("ix_ops_notify_targets_user_id", table_name="ops_notify_targets")
    op.drop_table("ops_notify_targets")
    sa.Enum(name="ops_notify_target_kind").drop(op.get_bind(), checkfirst=True)
