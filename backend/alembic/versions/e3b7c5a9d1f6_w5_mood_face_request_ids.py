"""SWAP 2.0, волна 5 (m17): журнал задач провайдера с её фото.

Гейты 22.10 (tester M-4, security M-4): `provider_request_id` писался только у готовой сборки и
только для последней попытки, поэтому брак, `nsfw` и сбои с её фото выпадали из просьбы об
удалении у Higgsfield. `mood_builds.face_request_ids` копит id каждой задачи, куда ушло её фото.

Аддитивно, default без перезаписи таблицы; откат снимает колонку.

Revision ID: e3b7c5a9d1f6
Revises: d5f2c9e1a8b4
Create Date: 2026-10-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e3b7c5a9d1f6"
down_revision = "d5f2c9e1a8b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mood_builds",
        sa.Column(
            "face_request_ids",
            postgresql.ARRAY(sa.String(64)),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("mood_builds", "face_request_ids")
