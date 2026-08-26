"""look_item layout delta (D-119)

Ручная раскладка вещей на сцене образа: сдвиг, масштаб, поворот и вынос на передний план — ДЕЛЬТОЙ
к детерминированной позе (см. docstring полей в `app/models/look_item.py`).

Все четыре колонки nullable и без server_default СОЗНАТЕЛЬНО: NULL здесь не «не заполнили», а
рабочее значение «этой вещи руками не касались, рисуй как раньше». Дефолт 0/1 сделал бы то же самое
арифметически, но стёр бы разницу между «поставили ровно на автоместо» и «не трогали» — а она нужна
кнопке «Сложить как было» и любому будущему изменению правил позы.

Пишется руками, а не автогенерацией: autogenerate на этой схеме предлагает попутно снести
несвязанные индексы (та же причина, что в b4d2f0916ae7).

Revision ID: d7f1c4a90b26
Revises: b4d2f0916ae7
Create Date: 2026-08-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d7f1c4a90b26"
down_revision = "b4d2f0916ae7"
branch_labels = None
depends_on = None

_COLS = ("layout_dx", "layout_dy", "layout_scale", "layout_deg", "layout_z")


def upgrade() -> None:
    for name in _COLS:
        # layout_z — целое (порядок вынесения вещи вперёд), остальные — доли и множители.
        kind = sa.Integer() if name == "layout_z" else sa.Float()
        op.add_column("look_items", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name in reversed(_COLS):
        op.drop_column("look_items", name)
