"""D-72: feedback table — «Написать нам» (alpha bug/wish channel). Free-text UGC tied to a user,
triaged in the CRM (NEW → SEEN → DONE, forward-only). Retention purge N days after DONE
(workers/retention.purge_feedback).

Revision ID: a2f4c6b8d1e3
Revises: c3f8a1d6e40b
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a2f4c6b8d1e3"
down_revision: str | None = "c3f8a1d6e40b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "kind", sa.Enum("BUG", "WISH", "OTHER", name="feedback_kind"), nullable=False
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("app_version", sa.String(length=40), nullable=True),
        sa.Column(
            "platform",
            sa.Enum("IOS", "ANDROID", name="feedback_platform"),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.Enum("NEW", "SEEN", "DONE", name="feedback_status"),
            server_default="NEW",
            nullable=False,
        ),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_feedback_user_id", "feedback", ["user_id"])
    op.create_index("ix_feedback_status_id", "feedback", ["status", "id"])


def downgrade() -> None:
    op.drop_index("ix_feedback_status_id", table_name="feedback")
    op.drop_index("ix_feedback_user_id", table_name="feedback")
    op.drop_table("feedback")
    sa.Enum(name="feedback_status").drop(op.get_bind())
    sa.Enum(name="feedback_platform").drop(op.get_bind())
    sa.Enum(name="feedback_kind").drop(op.get_bind())
