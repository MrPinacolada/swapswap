"""user_blocks_reports_d63 — block + report a user (Play UGC compliance)

Revision ID: e6a1d4c8b3f7
Revises: d5f2c8a7b3e1
Create Date: 2026-07-16 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "e6a1d4c8b3f7"
down_revision: str | None = "d5f2c8a7b3e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# create_type=False: the types are created explicitly (checkfirst) in upgrade(); without this
# the create_table below would emit a SECOND CREATE TYPE and fail with DuplicateObjectError.
user_report_reason = postgresql.ENUM(
    "HARASSMENT",
    "SCAM_NO_SHOW",
    "INAPPROPRIATE_PROFILE",
    "SPAM",
    "FAKE_ACCOUNT",
    "OTHER",
    name="user_report_reason",
    create_type=False,
)
user_report_resolution = postgresql.ENUM(
    "DISMISSED", "WARNED", "BANNED", name="user_report_resolution", create_type=False
)


def upgrade() -> None:
    # D-63: block list — directional rows, symmetric enforcement (feed/profile/request).
    op.create_table(
        "user_blocks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "blocker_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "blocked_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("blocker_id", "blocked_id", name="uq_user_block_pair"),
    )
    op.create_index("ix_user_blocks_blocker_id", "user_blocks", ["blocker_id"])
    op.create_index("ix_user_blocks_blocked_id", "user_blocks", ["blocked_id"])

    # D-63: user reports — the CRM moderation queue (resolved_at NULL = open).
    user_report_reason.create(op.get_bind(), checkfirst=True)
    user_report_resolution.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "user_reports",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "reporter_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reported_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", user_report_reason, nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "source_deal_id",
            sa.BigInteger(),
            sa.ForeignKey("deals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolution", user_report_resolution, nullable=True),
    )
    op.create_index("ix_user_reports_reporter_id", "user_reports", ["reporter_id"])
    op.create_index("ix_user_reports_reported_user_id", "user_reports", ["reported_user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_reports_reported_user_id", table_name="user_reports")
    op.drop_index("ix_user_reports_reporter_id", table_name="user_reports")
    op.drop_table("user_reports")
    user_report_resolution.drop(op.get_bind(), checkfirst=True)
    user_report_reason.drop(op.get_bind(), checkfirst=True)
    op.drop_index("ix_user_blocks_blocked_id", table_name="user_blocks")
    op.drop_index("ix_user_blocks_blocker_id", table_name="user_blocks")
    op.drop_table("user_blocks")
