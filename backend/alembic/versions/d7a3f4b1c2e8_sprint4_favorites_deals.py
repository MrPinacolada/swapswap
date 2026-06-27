"""favorites + deals + item PENDING_ACCEPTANCE (Sprint 4 pivot, D-18..D-23)

Revision ID: d7a3f4b1c2e8
Revises: c5e2d9b7a1f3
Create Date: 2026-06-27 11:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd7a3f4b1c2e8'
down_revision: str | None = 'c5e2d9b7a1f3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # item_status gains PENDING_ACCEPTANCE (D-18). ADD VALUE is allowed in a txn on PG12+
    # as long as the new value is not USED in the same txn (it isn't here).
    op.execute("ALTER TYPE item_status ADD VALUE IF NOT EXISTS 'PENDING_ACCEPTANCE' BEFORE 'RESERVED'")

    # ledger rows can now reference a Deal (D-07 audit; HOLD keyed by deal id).
    op.add_column('points_transactions', sa.Column('related_deal_id', sa.BigInteger(), nullable=True))

    op.create_table(
        'favorites',
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('item_id', sa.BigInteger(), nullable=False),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['item_id'], ['items.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'item_id', name='uq_favorite_user_item'),
    )
    op.create_index(op.f('ix_favorites_item_id'), 'favorites', ['item_id'], unique=False)
    op.create_index(op.f('ix_favorites_user_id'), 'favorites', ['user_id'], unique=False)

    op.create_table(
        'deals',
        sa.Column('item_id', sa.BigInteger(), nullable=False),
        sa.Column('giver_id', sa.BigInteger(), nullable=False),
        sa.Column('receiver_id', sa.BigInteger(), nullable=False),
        sa.Column(
            'status',
            sa.Enum(
                'REQUESTED', 'AGREED', 'GIVER_CONFIRMED', 'DISPUTED', 'COMPLETED', 'CANCELLED',
                name='deal_status',
            ),
            nullable=False,
        ),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('giver_confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('receiver_confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('disputed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['item_id'], ['items.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['giver_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['receiver_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_deals_item_id'), 'deals', ['item_id'], unique=False)
    op.create_index(op.f('ix_deals_giver_id'), 'deals', ['giver_id'], unique=False)
    op.create_index(op.f('ix_deals_receiver_id'), 'deals', ['receiver_id'], unique=False)
    op.create_index(op.f('ix_deals_status'), 'deals', ['status'], unique=False)
    # single-slot: one non-cancelled deal per item; re-request allowed after CANCELLED.
    op.create_index(
        'uq_deal_live_item',
        'deals',
        ['item_id'],
        unique=True,
        postgresql_where=sa.text("status <> 'CANCELLED'"),
    )


def downgrade() -> None:
    op.drop_index('uq_deal_live_item', table_name='deals')
    op.drop_index(op.f('ix_deals_status'), table_name='deals')
    op.drop_index(op.f('ix_deals_receiver_id'), table_name='deals')
    op.drop_index(op.f('ix_deals_giver_id'), table_name='deals')
    op.drop_index(op.f('ix_deals_item_id'), table_name='deals')
    op.drop_table('deals')
    op.drop_index(op.f('ix_favorites_user_id'), table_name='favorites')
    op.drop_index(op.f('ix_favorites_item_id'), table_name='favorites')
    op.drop_table('favorites')
    op.drop_column('points_transactions', 'related_deal_id')
    sa.Enum(name='deal_status').drop(op.get_bind())
    # NOTE: PostgreSQL cannot DROP a value from an enum — item_status keeps PENDING_ACCEPTANCE.
