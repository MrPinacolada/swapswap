"""NEEDS_REVIEW status + user_consents + trans-border consent (Sprint 7, D-27/D-28)

Revision ID: a1b2c3d4e5f7
Revises: f1a2b3c4d5e6
Create Date: 2026-06-27 18:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a1b2c3d4e5f7'
down_revision: str | None = 'f1a2b3c4d5e6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # D-27: low-confidence / provider-flagged items wait in the manual queue. PG16 allows
    # ADD VALUE inside a transaction (the value isn't used in this same migration).
    op.execute("ALTER TYPE item_status ADD VALUE IF NOT EXISTS 'NEEDS_REVIEW'")

    # D-28: trans-border (ст.12) consent gates item upload (photos → Gemini). Denormalized
    # fast gate; server_default backfills existing rows.
    op.add_column(
        'users',
        sa.Column(
            'trans_border_consent', sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )

    # D-28: append-only per-purpose consent audit (ст.9 152-ФЗ). Proves WHICH purposes the
    # subject accepted, at which document version (doc_hash pins the text).
    op.create_table(
        'user_consents',
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('consent_version', sa.String(length=20), nullable=False),
        sa.Column('phone_pd', sa.Boolean(), nullable=False),
        sa.Column('geo_pd', sa.Boolean(), nullable=False),
        sa.Column('trans_border', sa.Boolean(), nullable=False),
        sa.Column('age18', sa.Boolean(), nullable=False),
        sa.Column('tos', sa.Boolean(), nullable=False),
        sa.Column('doc_hash_pp', sa.String(length=64), nullable=True),
        sa.Column('doc_hash_tos', sa.String(length=64), nullable=True),
        sa.Column('platform', sa.String(length=20), nullable=True),
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_user_consents_user_id', 'user_consents', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_user_consents_user_id', table_name='user_consents')
    op.drop_table('user_consents')
    op.drop_column('users', 'trans_border_consent')
    # The NEEDS_REVIEW enum value is left in place: PostgreSQL cannot DROP an enum value
    # without recreating the type (same dev-ergonomics note as the Sprint-1 enum downgrade).
