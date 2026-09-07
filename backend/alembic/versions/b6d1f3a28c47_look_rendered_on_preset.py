"""looks.rendered_on_preset — на готовой фигуре нарисован кадр или на своём фото

Security-ревью 2026-09-04 (остаток HIGH-2): CRM «Образы дня» отдаёт кадр примерки только если он
нарисован на нашем стоке. Судить об этом по текущей фигуре человека нельзя — фигуру меняют, а
кадры переживают смену (D-123): переключился с своего фото на сток, и кадр на его теле показался
бы. Поэтому источник пишется в момент рендера. Бэкфилла нет: у старых кадров правды уже нет, и
NULL честно значит «не знаем» — CRM тогда закрывается осторожно.

Revision ID: b6d1f3a28c47
Revises: a5c9e2b74f10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b6d1f3a28c47"
down_revision: str | None = "a5c9e2b74f10"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("looks", sa.Column("rendered_on_preset", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("looks", "rendered_on_preset")
