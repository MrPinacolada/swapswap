"""B-05 condition: LIKE_NEW enum value + declared_condition / condition_note / defect_flags

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-06-28 16:30:00.000000

B-05: a 4th freshness level (LIKE_NEW) drives a new D-02 price factor; the user now declares the
condition at upload (`declared_condition`), the neuro-sanitizer verifies it, and on a material
overstatement the effective `condition` is downgraded. `condition_note` is an optional free-text
hint; `defect_flags` are neuro-detected defect tags shown to the receiver (descriptive, not priced).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f6a7b8c9d0e1'
down_revision: str | None = 'e5f6a7b8c9d0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_item_condition = postgresql.ENUM(name='item_condition', create_type=False)


def upgrade() -> None:
    # PG 12+: ADD VALUE is allowed inside a transaction as long as it isn't used in the same one
    # (we only add columns below, never reference LIKE_NEW here).
    op.execute("ALTER TYPE item_condition ADD VALUE IF NOT EXISTS 'LIKE_NEW' BEFORE 'GOOD'")
    op.add_column('items', sa.Column('declared_condition', _item_condition, nullable=True))
    op.add_column('items', sa.Column('condition_note', sa.String(length=80), nullable=True))
    op.add_column('items', sa.Column('defect_flags', postgresql.ARRAY(sa.String()), nullable=True))


def downgrade() -> None:
    op.drop_column('items', 'defect_flags')
    op.drop_column('items', 'condition_note')
    op.drop_column('items', 'declared_condition')
    # The 'LIKE_NEW' enum value is intentionally left in place — removing an enum value requires
    # recreating the type and is not safely reversible.
