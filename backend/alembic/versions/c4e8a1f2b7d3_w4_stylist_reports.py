"""SWAP 2.0, волна 4 (m15): Нить — жалобы на ответ и счёт живых ответов.

Спека `18-wave4-spec.md` 9.2:

1. `stylist_reports` — жалоба на ответ Нити снимком (шаг 5): переживает «Очистить переписку» 90 дней,
   поэтому `message_id` без FK; удаление аккаунта обнуляет `user_id`.
2. Частичный уникальный индекс `feature_usage (feature, ref_id) WHERE feature = 'stylist_answer'` —
   один живой ответ считается в лимит один раз (1.4), даже если воркер записал его дважды.
3. Значения журнала CRM `STYLIST_REPORT_VIEW` / `STYLIST_REPORT_RESOLVED` (5.3).

Всё аддитивно; откат снимает индекс и таблицу, значения enum остаются (Postgres их не удаляет).

Revision ID: c4e8a1f2b7d3
Revises: 7b3e5d2a9c41
Create Date: 2026-10-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c4e8a1f2b7d3"
down_revision = "7b3e5d2a9c41"
branch_labels = None
depends_on = None

_ANSWER_INDEX = "uq_feature_usage_stylist_answer_ref"


def upgrade() -> None:
    op.create_table(
        "stylist_reports",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text()),
        sa.Column("question_text", sa.Text()),
        sa.Column("answer_text", sa.Text()),
        sa.Column("answer_looks", postgresql.JSONB()),
        sa.Column("model", sa.String(48)),
        sa.Column("prompt_v", sa.String(16)),
        sa.Column("status", sa.String(12), nullable=False, server_default="new"),
        sa.Column("reviewed_by", sa.BigInteger()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.Text()),
        sa.CheckConstraint(
            "reason IN ('body_health', 'offensive', 'wrong', 'ads', 'other')",
            name="ck_stylist_reports_reason",
        ),
        sa.CheckConstraint(
            "status IN ('new', 'reviewed', 'actioned')", name="ck_stylist_reports_status"
        ),
        sa.CheckConstraint("octet_length(comment) <= 1200", name="ck_stylist_reports_comment_len"),
        sa.CheckConstraint(
            "octet_length(question_text) <= 8000", name="ck_stylist_reports_question_len"
        ),
        sa.CheckConstraint(
            "octet_length(answer_text) <= 8000", name="ck_stylist_reports_answer_len"
        ),
    )
    op.create_index(
        "uq_stylist_reports_user_message",
        "stylist_reports",
        ["user_id", "message_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_index(
        "ix_stylist_reports_status_created", "stylist_reports", ["status", "created_at"]
    )
    op.create_index(
        _ANSWER_INDEX,
        "feature_usage",
        ["feature", "ref_id"],
        unique=True,
        postgresql_where=sa.text("feature = 'stylist_answer'"),
    )
    for value in ("STYLIST_REPORT_VIEW", "STYLIST_REPORT_RESOLVED"):
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_index(_ANSWER_INDEX, table_name="feature_usage")
    op.drop_index("ix_stylist_reports_status_created", table_name="stylist_reports")
    op.drop_index("uq_stylist_reports_user_message", table_name="stylist_reports")
    op.drop_table("stylist_reports")
