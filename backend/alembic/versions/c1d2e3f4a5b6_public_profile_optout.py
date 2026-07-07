"""#41 public profile: users.public_hidden opt-out

Revision ID: c1d2e3f4a5b6
Revises: d44a7031cabc
Create Date: 2026-07-07 13:30:00.000000

#41 public participant profile (GET /users/{id}/public + /items). The profile re-cuts data already
visible in the feed + the D-40 partner card, but to a WIDER audience (any authed user by id), so a
per-user opt-out is the PM-approved 152-ФЗ minimisation safeguard: public_hidden=true → the profile
+ items endpoints 404 (anti-enumeration). Existing rows default visible (false).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c1d2e3f4a5b6'
down_revision: str | None = 'd44a7031cabc'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('public_hidden', sa.Boolean(), nullable=False, server_default='false'),
    )


def downgrade() -> None:
    op.drop_column('users', 'public_hidden')
