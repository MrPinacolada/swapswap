"""User.bio — free-text «о себе» on the profile (B-04)

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-28 14:30:00.000000

B-04: optional public profile text shown to deal participants. Nullable, capped 160 at the
column (Pydantic enforces 120, UX + 152-ФЗ minimization). Cleared immediately on account deletion.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e5f6a7b8c9d0'
down_revision: str | None = 'd4e5f6a7b8c9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('bio', sa.String(length=160), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'bio')
