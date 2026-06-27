"""Retention anchors + account deletion + consent survival + analytics + push (Sprint 8)

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f7
Create Date: 2026-06-27 21:00:00.000000

D-32 (Item.activated_at/terminal_at, Deal.cancelled_at) · D-33 (User.deleted_at, phone→80,
UserConsent FK CASCADE→SET NULL) · D-34 (analytics_events) · D-30 (device_tokens).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'b2c3d4e5f6a7'
down_revision: str | None = 'a1b2c3d4e5f7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # D-32 retention anchors (auto-stamped by the lifecycle listener).
    op.add_column('items', sa.Column('activated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('items', sa.Column('terminal_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('deals', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))

    # D-33 account deletion + wider phone (holds `pseudo:{hmac}`).
    op.add_column('users', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_users_deleted_at', 'users', ['deleted_at'], unique=False)
    op.alter_column('users', 'phone', type_=sa.String(length=80), existing_nullable=False)

    # D-33 consent audit survives account deletion: CASCADE → SET NULL (user_id nullable).
    op.alter_column('user_consents', 'user_id', existing_type=sa.BigInteger(), nullable=True)
    op.drop_constraint('user_consents_user_id_fkey', 'user_consents', type_='foreignkey')
    op.create_foreign_key(
        'user_consents_user_id_fkey', 'user_consents', 'users',
        ['user_id'], ['id'], ondelete='SET NULL',
    )

    # D-34 analytics (anonymized; no FK so events outlive user deletion).
    op.create_table(
        'analytics_events',
        sa.Column('event_type', sa.String(length=60), nullable=False),
        sa.Column('session_id', sa.String(length=64), nullable=True),
        sa.Column('item_id', sa.BigInteger(), nullable=True),
        sa.Column('deal_id', sa.BigInteger(), nullable=True),
        sa.Column('props', postgresql.JSONB(), nullable=True),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_analytics_events_event_type', 'analytics_events', ['event_type'])
    op.create_index('ix_analytics_type_created', 'analytics_events', ['event_type', 'created_at'])

    # D-30 push device tokens.
    op.create_table(
        'device_tokens',
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('token', sa.String(length=500), nullable=False),
        sa.Column('platform', sa.String(length=30), nullable=False),
        sa.Column(
            'updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'platform', name='uq_device_token_user_platform'),
    )
    op.create_index('ix_device_tokens_user_id', 'device_tokens', ['user_id'])


def downgrade() -> None:
    op.drop_table('device_tokens')
    op.drop_index('ix_analytics_type_created', table_name='analytics_events')
    op.drop_index('ix_analytics_events_event_type', table_name='analytics_events')
    op.drop_table('analytics_events')

    op.drop_constraint('user_consents_user_id_fkey', 'user_consents', type_='foreignkey')
    op.create_foreign_key(
        'user_consents_user_id_fkey', 'user_consents', 'users',
        ['user_id'], ['id'], ondelete='CASCADE',
    )
    op.alter_column('user_consents', 'user_id', existing_type=sa.BigInteger(), nullable=False)

    op.alter_column('users', 'phone', type_=sa.String(length=20), existing_nullable=False)
    op.drop_index('ix_users_deleted_at', table_name='users')
    op.drop_column('users', 'deleted_at')

    op.drop_column('deals', 'cancelled_at')
    op.drop_column('items', 'terminal_at')
    op.drop_column('items', 'activated_at')
