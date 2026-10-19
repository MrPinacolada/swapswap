"""SWAP 2.0, волна 0 (m9): тред и память стилиста Нити.

Спека §1.2, README §23. `author_kind='human'` — место под живых стилистов следующего MVP.
Отправка идемпотентна по `(user_id, client_msg_id)`. Потолки текста и JSON на уровне схемы
(security 19.10), Pydantic-капы волны 4 — поверх.

Откат: обе таблицы снимаются.

Revision ID: 55952d2d64b0
Revises: ccbad1cee03a
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "55952d2d64b0"
down_revision = "ccbad1cee03a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stylist_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("author_kind", sa.String(8), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("text", sa.Text()),
        sa.Column("payload", JSONB()),
        sa.Column("client_msg_id", sa.String(36)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("model", sa.String(48)),
        sa.CheckConstraint(
            "author_kind IN ('user', 'nit', 'human')", name="ck_stylist_messages_author"
        ),
        sa.CheckConstraint(
            "kind IN ('text', 'look', 'chips', 'system')", name="ck_stylist_messages_kind"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'answering', 'done', 'failed')",
            name="ck_stylist_messages_status",
        ),
        sa.CheckConstraint("octet_length(text) <= 8000", name="ck_stylist_messages_text_len"),
        sa.CheckConstraint(
            "pg_column_size(payload) <= 65536", name="ck_stylist_messages_payload_size"
        ),
    )
    op.create_index(
        "uq_stylist_messages_client_msg",
        "stylist_messages",
        ["user_id", "client_msg_id"],
        unique=True,
        postgresql_where=sa.text("client_msg_id IS NOT NULL"),
    )
    op.create_index(
        "ix_stylist_messages_user_created", "stylist_messages", ["user_id", "created_at"]
    )
    op.create_table(
        "stylist_memory",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("facts", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_message_id", sa.BigInteger()),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("octet_length(summary) <= 8000", name="ck_stylist_memory_summary"),
        sa.CheckConstraint("pg_column_size(facts) <= 65536", name="ck_stylist_memory_facts"),
    )


def downgrade() -> None:
    op.drop_table("stylist_memory")
    op.drop_table("stylist_messages")
