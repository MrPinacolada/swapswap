"""User.geo_consent — geo (ст.9) consent snapshot for the post-login consent gate (B-08)

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-06-27 22:30:00.000000

B-08: consent moves to a post-login gate. Precise GPS (lat/lon) is ст.9 PD → gated behind
geo_consent (mirrors trans_border_consent). Manual district (D-17) stays allowed without it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c3d4e5f6a7b8'
down_revision: str | None = 'b2c3d4e5f6a7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('geo_consent', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column('users', 'geo_consent')
