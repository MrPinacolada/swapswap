"""D-128: ответы команды на обращения «Написать нам» + серверный курсор прочтения.

`feedback_replies.feedback_id` → ON DELETE CASCADE: `purge_feedback` физически удаляет
обращение через `feedback_retention_days` после DONE, и ответы обязаны уходить вместе с ним,
иначе останутся сиротами. `author_id` → ON DELETE SET NULL (аудит модератора, как
`user_reports.resolved_by`).

Revision ID: d1f4a8c2e9b7
Revises: c4f2a9d18e07
Create Date: 2026-08-30
"""

import sqlalchemy as sa
from alembic import op

revision = "d1f4a8c2e9b7"
down_revision = "c4f2a9d18e07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedback_replies",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("feedback_id", sa.BigInteger(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["feedback_id"], ["feedback.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_feedback_reply_feedback_id", "feedback_replies", ["feedback_id", "id"])
    op.add_column(
        "feedback",
        sa.Column("user_read_up_to", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("feedback", "user_read_up_to")
    op.drop_index("ix_feedback_reply_feedback_id", table_name="feedback_replies")
    op.drop_table("feedback_replies")
