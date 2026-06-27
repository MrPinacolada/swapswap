"""drop interests table + interest_status enum (Sprint 4 Interest teardown, D-18)

Revision ID: e8b4c5d2f1a9
Revises: d7a3f4b1c2e8
Create Date: 2026-06-27 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e8b4c5d2f1a9'
down_revision: str | None = 'd7a3f4b1c2e8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Interest is retired (D-18): swipe-right is now a Favorite; the deal carries the hold.
    # related_interest_id stays on points_transactions for historical ledger rows (no FK).
    op.drop_index('uq_interest_active_chosen', table_name='interests')
    op.drop_index(op.f('ix_interests_status'), table_name='interests')
    op.drop_index(op.f('ix_interests_user_id'), table_name='interests')
    op.drop_index(op.f('ix_interests_item_id'), table_name='interests')
    op.drop_table('interests')
    sa.Enum(name='interest_status').drop(op.get_bind())


def downgrade() -> None:
    op.create_table(
        'interests',
        sa.Column('item_id', sa.BigInteger(), nullable=False),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column(
            'status',
            sa.Enum('ACTIVE', 'CHOSEN', 'REJECTED', 'CANCELLED', name='interest_status'),
            nullable=False,
        ),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['item_id'], ['items.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_interests_item_id'), 'interests', ['item_id'], unique=False)
    op.create_index(op.f('ix_interests_user_id'), 'interests', ['user_id'], unique=False)
    op.create_index(op.f('ix_interests_status'), 'interests', ['status'], unique=False)
    op.create_index(
        'uq_interest_active_chosen',
        'interests',
        ['item_id', 'user_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('ACTIVE', 'CHOSEN')"),
    )
