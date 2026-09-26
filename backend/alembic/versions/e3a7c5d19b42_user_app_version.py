"""users.last_app_version / last_update_id — на какой сборке и OTA сидит человек (D-161).

Revision ID: e3a7c5d19b42
Revises: 1cd84811b91a
Create Date: 2026-09-26
"""

import sqlalchemy as sa
from alembic import op

revision = "e3a7c5d19b42"
down_revision = "1cd84811b91a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_app_version", sa.String(length=20), nullable=True))
    op.add_column("users", sa.Column("last_update_id", sa.String(length=36), nullable=True))
    op.add_column(
        "users", sa.Column("last_update_created_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("last_app_seen_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "last_app_seen_on")
    op.drop_column("users", "last_update_created_at")
    op.drop_column("users", "last_update_id")
    op.drop_column("users", "last_app_version")
