"""item_size: края шкал — обувь с 35, детская обувь до 40, рост до 176 (владелец 23.09)

После разбора размеров Спортмастера (роадмап Shop §7 п. 14) 1 657 SKU детской обуви 36–40,
207 SKU женской обуви 35 и ~890 SKU роста 164–176 остались метками без `size`: наши шкалы D-52
кончались на 35 / начинались с 36 / кончались на 158. Владелец: «давай расширим шкалу».
Значения добавляются С ПОЗИЦИЕЙ (`BEFORE` / `AFTER`), чтобы порядок enum'а в базе совпадал с
порядком в `ItemSize`: по нему сортируются чипы и `sizes_in_stock`.

`ADD VALUE` допустим в транзакции на PG12+, пока новое значение не используется в той же
транзакции; `IF NOT EXISTS` делает шаг идемпотентным. Откат enum'а PostgreSQL не умеет —
`downgrade` пустой, как у соседних миграций с ADD VALUE.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
"""

from __future__ import annotations

from alembic import op

revision = "e0f1a2b3c4d5"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None

_ADDITIONS: tuple[tuple[str, str, str], ...] = (
    ("SHOE_35", "BEFORE", "SHOE_36"),
    ("KIDS_H_164", "AFTER", "KIDS_H_158"),
    ("KIDS_H_170", "AFTER", "KIDS_H_164"),
    ("KIDS_H_176", "AFTER", "KIDS_H_170"),
    ("KIDS_S_36", "AFTER", "KIDS_S_35"),
    ("KIDS_S_37", "AFTER", "KIDS_S_36"),
    ("KIDS_S_38", "AFTER", "KIDS_S_37"),
    ("KIDS_S_39", "AFTER", "KIDS_S_38"),
    ("KIDS_S_40", "AFTER", "KIDS_S_39"),
)


def upgrade() -> None:
    for value, where, anchor in _ADDITIONS:
        op.execute(f"ALTER TYPE item_size ADD VALUE IF NOT EXISTS '{value}' {where} '{anchor}'")


def downgrade() -> None:
    # Значения enum'а PostgreSQL не удаляет; строки с новыми размерами остались бы битыми.
    pass
