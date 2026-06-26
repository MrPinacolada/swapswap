"""interests + swipe_lefts (Sprint 3)

Revision ID: b3f1a2c4d5e6
Revises: 97312dfdafb1
Create Date: 2026-06-26 16:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b3f1a2c4d5e6'
down_revision: str | None = '97312dfdafb1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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
    # One live interest per (item, user); re-interest allowed after CANCELLED/REJECTED.
    op.create_index(
        'uq_interest_active_chosen',
        'interests',
        ['item_id', 'user_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('ACTIVE', 'CHOSEN')"),
    )

    op.create_table(
        'swipe_lefts',
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('item_id', sa.BigInteger(), nullable=False),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['item_id'], ['items.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'item_id', name='uq_swipe_left_user_item'),
    )
    op.create_index(op.f('ix_swipe_lefts_item_id'), 'swipe_lefts', ['item_id'], unique=False)
    op.create_index(op.f('ix_swipe_lefts_user_id'), 'swipe_lefts', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_swipe_lefts_user_id'), table_name='swipe_lefts')
    op.drop_index(op.f('ix_swipe_lefts_item_id'), table_name='swipe_lefts')
    op.drop_table('swipe_lefts')
    op.drop_index('uq_interest_active_chosen', table_name='interests')
    op.drop_index(op.f('ix_interests_status'), table_name='interests')
    op.drop_index(op.f('ix_interests_user_id'), table_name='interests')
    op.drop_index(op.f('ix_interests_item_id'), table_name='interests')
    op.drop_table('interests')
    sa.Enum(name='interest_status').drop(op.get_bind())
