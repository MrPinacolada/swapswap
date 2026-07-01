"""B-13 try-on: Цель-5 consent columns (users.tryon_consent + user_consents.tryon)

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-06-28 18:00:00.000000

B-13/D-37: virtual try-on (fashn.ai) sends the user's BODY photo to a foreign provider — a
sensitive PD category needing its OWN trans-border purpose (Цель 5), separate from item-photo
moderation (Цель 4). Consent is captured point-of-use: `users.tryon_consent` is the fast gate on
`POST /tryon`; `user_consents.tryon` records the grant in the append-only audit trail. Both default
False (existing rows = no try-on consent on file).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a7b8c9d0e1f2'
down_revision: str | None = 'f6a7b8c9d0e1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('tryon_consent', sa.Boolean(), nullable=False, server_default='false'),
    )
    op.add_column(
        'user_consents',
        sa.Column('tryon', sa.Boolean(), nullable=False, server_default='false'),
    )


def downgrade() -> None:
    op.drop_column('user_consents', 'tryon')
    op.drop_column('users', 'tryon_consent')
