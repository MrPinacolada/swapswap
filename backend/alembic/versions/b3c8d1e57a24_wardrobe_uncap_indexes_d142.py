"""D-142: индексы гардероба под снятые потолки и пагинацию.

Три изменения, все чисто индексные — данных не трогают, бэкфилла нет:

1. Снимается `ix_wardrobe_items_user_reviewed` на (user_id, reviewed_at). Он был мёртвым с
   рождения: предикат колоды разбора считался на питоне, и ни один запрос по `reviewed_at` не
   фильтровал и не сортировал. Платили за него на каждой отметке разбора.
2. Заводится `ix_wardrobe_items_review_deck` — партиал по своим вещам под новый SQL-предикат
   колоды. Селективность там дают `source_type` и `created_at`, а не `reviewed_at`: порог решения
   зависит от `review_decision`, то есть это дизъюнкция трёх условий, а не диапазон.
3. Заводится `ix_wardrobe_items_user_order` под keyset-курсор списка. Выражения в том же порядке,
   в котором сортирует `_ORDER_KEY` в сервисе, и все по возрастанию (`id DESC` записан как `-id`).

CONCURRENTLY не используется сознательно: в репозитории его нет нигде, он требует autocommit и
сломал бы атомарность ревизии, а таблица маленькая. На корректность индексы не влияют — без них
Postgres берёт `ix_wardrobe_items_user_id` и досортировывает, поэтому откат безопасен.

Revision ID: b3c8d1e57a24
Revises: a1f7c4e02b95
"""

from __future__ import annotations

from alembic import op

revision = "b3c8d1e57a24"
down_revision = "a1f7c4e02b95"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_wardrobe_items_user_reviewed", table_name="wardrobe_items")
    op.create_index(
        "ix_wardrobe_items_review_deck",
        "wardrobe_items",
        ["user_id", "created_at"],
        postgresql_where="source_type = 'OWN'",
    )
    op.execute(
        "CREATE INDEX ix_wardrobe_items_user_order ON wardrobe_items "
        "(user_id, (sort_order IS NOT NULL), COALESCE(sort_order, 0), (-id))"
    )


def downgrade() -> None:
    op.drop_index("ix_wardrobe_items_user_order", table_name="wardrobe_items")
    op.drop_index("ix_wardrobe_items_review_deck", table_name="wardrobe_items")
    op.create_index(
        "ix_wardrobe_items_user_reviewed", "wardrobe_items", ["user_id", "reviewed_at"]
    )
