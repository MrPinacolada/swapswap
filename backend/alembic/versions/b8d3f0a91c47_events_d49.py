"""events_d49 — admin-published offline-swap announcements + per-user seen-state

Revision ID: b8d3f0a91c47
Revises: f7eb991d27cd
Create Date: 2026-07-08 15:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "b8d3f0a91c47"
down_revision: str | None = "f7eb991d27cd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# create_type=False: we create the type explicitly (checkfirst) in upgrade(); without this the
# create_table below would emit a SECOND CREATE TYPE and fail with DuplicateObjectError.
event_status = postgresql.ENUM(
    "DRAFT", "PUBLISHED", "ENDED", "CANCELLED", name="event_status", create_type=False
)


def upgrade() -> None:
    # D-49: admin-only event announcements. Precise public-venue address (no D-43 obfuscation).
    event_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("address", sa.String(length=300), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cover_image", sa.String(length=500), nullable=True),
        sa.Column(
            "status",
            event_status,
            server_default="DRAFT",
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_events_city", "events", ["city"])
    op.create_index("ix_events_ends_at", "events", ["ends_at"])
    op.create_index("ix_events_status", "events", ["status"])
    op.create_index("ix_events_active", "events", ["status", "city", "ends_at"])

    op.create_table(
        "event_seen",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "event_id",
            sa.BigInteger(),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("event_seen")
    op.drop_index("ix_events_active", table_name="events")
    op.drop_index("ix_events_status", table_name="events")
    op.drop_index("ix_events_ends_at", table_name="events")
    op.drop_index("ix_events_city", table_name="events")
    op.drop_table("events")
    event_status.drop(op.get_bind(), checkfirst=True)
