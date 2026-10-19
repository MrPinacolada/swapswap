"""SWAP 2.0, волна 0 (m8): оферта подписки в журнале согласий.

Спека §1.2. Своя цель и хэш текста оферты. Возраст — существующая `age18`, дубль не заводится
(security 19.10). Отзыв согласия — новая строка журнала, колонок для него не нужно.

Откат: две колонки снимаются.

Revision ID: ccbad1cee03a
Revises: fda4a923e3cb
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "ccbad1cee03a"
down_revision = "fda4a923e3cb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_consents", sa.Column("oferta", sa.Boolean()))
    op.add_column("user_consents", sa.Column("doc_hash_oferta", sa.String(64)))


def downgrade() -> None:
    op.drop_column("user_consents", "doc_hash_oferta")
    op.drop_column("user_consents", "oferta")
