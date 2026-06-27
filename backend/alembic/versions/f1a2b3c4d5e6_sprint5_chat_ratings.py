"""chat_messages + user moderation/rating-penalty/ban (Sprint 5, D-13/D-22/D-24/D-25)

Revision ID: f1a2b3c4d5e6
Revises: e8b4c5d2f1a9
Create Date: 2026-06-27 15:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'f1a2b3c4d5e6'
down_revision: str | None = 'e8b4c5d2f1a9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # User: rating-penalty accumulator (D-22 discrete penalties), temp-ban (D-22 fraud),
    # moderator flag (D-24). server_default backfills existing rows in one statement.
    op.add_column(
        'users',
        sa.Column('rating_penalty', sa.Float(), server_default='0.0', nullable=False),
    )
    op.add_column('users', sa.Column('banned_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        'users',
        sa.Column('is_moderator', sa.Boolean(), server_default=sa.false(), nullable=False),
    )

    # Deal chat (D-25): immutable, sender_id NULL = system message. Deal timestamp columns
    # (giver_confirmed_at / receiver_confirmed_at / disputed_at) already exist from Sprint 4.
    op.create_table(
        'chat_messages',
        sa.Column('deal_id', sa.BigInteger(), nullable=False),
        sa.Column('sender_id', sa.BigInteger(), nullable=True),
        sa.Column('text', sa.String(length=2000), nullable=False),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['deal_id'], ['deals.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['sender_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_chat_deal_id', 'chat_messages', ['deal_id', 'id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_chat_deal_id', table_name='chat_messages')
    op.drop_table('chat_messages')
    op.drop_column('users', 'is_moderator')
    op.drop_column('users', 'banned_until')
    op.drop_column('users', 'rating_penalty')
