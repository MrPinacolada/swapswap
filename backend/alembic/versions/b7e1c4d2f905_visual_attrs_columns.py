"""Визуальные атрибуты вещи гардероба — колонка под §12.2 (docs/architecture/feed-signals.md).

`wardrobe_items.visual_attrs` (JSONB) — блок девяти осей из wardrobe-детекта (Haiku). Колонка
БЛОКИРУЮЩАЯ для транспорта §12.2: детект стейтлесс и отдаёт подсказку клиенту, вещь создаётся
отдельным `POST /wardrobe/items` с полями формы — хранить блок больше некуда. Писатель —
`wardrobe_service.add_own_item` / `add_feed_item`, читатель — подбор образов.

Эхо от клиента — недоверенный вход: его прогоняет тот же `moderation.parse_visual_attrs` на
сервере (прецедент рядом — `category_key`, который валидируется по живой таблице Category),
иначе через форму в JSONB поехало бы что угодно.

Поле nullable без server_default: NULL = «вещь заведена до §12.2 либо оси не заполнились» —
это рабочее значение, а не дырка, и бэкфилл не требуется.

Ревью 2026-08-28: вторая половина этой миграции — `items.visual_attrs` (JSONB + partial-GIN) —
ВЫРЕЗАНА до появления реального читателя. Колонку не маппила модель Item, модерация пишет блок
в `moderation_meta['visual_attrs']` (осознанный дизайн `_audit_meta`), читателя не было:
мёртвая колонка расходилась бы с тестовой схемой (Base.metadata.create_all), платила GIN на
каждой вставке items ради вечного NULL и попала бы под нож следующего autogenerate. Когда §13
(атрибутные срезы ленты) заведёт читателя — отдельная миграция + маппинг + одна строка в
`_apply_verdict`.

Revision ID: b7e1c4d2f905
Revises: a3c9e5f17b42
Create Date: 2026-08-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7e1c4d2f905"
down_revision = "a3c9e5f17b42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wardrobe_items", sa.Column("visual_attrs", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("wardrobe_items", "visual_attrs")
