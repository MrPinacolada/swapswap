"""D-137: разбор гардероба + мост «шкаф → лента».

Три колонки в `wardrobe_items`, один enum-тип и два индекса. Написана руками, не autogenerate
(прецедент f4d8b2a91c37: автогенерация здесь предлагает сносить посторонние индексы).

**Бэкфилла нет и не нужно.** `reviewed_at IS NULL` = «вещь ещё не разбирали», это рабочее значение
предиката, а не пропуск; `published_item_id IS NULL` = «в ленту не уезжала». Весь существующий шкаф
честно неразобран и неопубликован.

`published_item_id` — ОТДЕЛЬНАЯ колонка, а не переиспользованный `item_id`: тот держит обратную
ссылку на чужую вещь-ИСТОЧНИК у FEED_ITEM. Своя же опубликованная вещь, импортированная обратно из
ленты, даёт ДВЕ строки на один `Item` (OWN + FEED_ITEM) — это штатный случай (§4 BA-гейта), и на
одном поле два смысла разъехались бы именно на нём.

Партиал-уник `(published_item_id) WHERE source_type='OWN' AND published_item_id IS NOT NULL` —
инвариант «одна вещь шкафа = не более одной живой публикации». Обычный UNIQUE не годится: NULL'ов
здесь заведомо большинство (весь импорт из ленты и всё неопубликованное), а условие по
`source_type` держит непересечение с `uq_wardrobe_user_feed_item`.

Revision ID: a1f7c4e02b95
Revises: c7e4a91b60d3
Create Date: 2026-09-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a1f7c4e02b95"
down_revision = "c7e4a91b60d3"
branch_labels = None
depends_on = None

# create_type=False: тип создаётся явно (checkfirst) в upgrade(); иначе add_column выпустил бы
# ВТОРОЙ CREATE TYPE и упал с DuplicateObjectError (прецедент b8d3f0a91c47 / c7a4e9b21f36).
wardrobe_review_decision = postgresql.ENUM(
    "KEEP",
    "LATER",
    name="wardrobe_review_decision",
    create_type=False,
)


def upgrade() -> None:
    wardrobe_review_decision.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "wardrobe_items", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "wardrobe_items", sa.Column("review_decision", wardrobe_review_decision, nullable=True)
    )
    op.add_column("wardrobe_items", sa.Column("published_item_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_wardrobe_items_published_item_id",
        "wardrobe_items",
        "items",
        ["published_item_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_wardrobe_published_item",
        "wardrobe_items",
        ["published_item_id"],
        unique=True,
        postgresql_where=sa.text("source_type = 'OWN' AND published_item_id IS NOT NULL"),
    )
    # Колода разбора: «мои вещи, отсортированные по отметке». Ведущий `user_id` уже проиндексирован
    # одиночно, но тогда `reviewed_at` пришлось бы читать из строк.
    op.create_index("ix_wardrobe_items_user_reviewed", "wardrobe_items", ["user_id", "reviewed_at"])


def downgrade() -> None:
    op.drop_index("ix_wardrobe_items_user_reviewed", table_name="wardrobe_items")
    op.drop_index("uq_wardrobe_published_item", table_name="wardrobe_items")
    op.drop_constraint("fk_wardrobe_items_published_item_id", "wardrobe_items", type_="foreignkey")
    op.drop_column("wardrobe_items", "published_item_id")
    op.drop_column("wardrobe_items", "review_decision")
    op.drop_column("wardrobe_items", "reviewed_at")
    wardrobe_review_decision.drop(op.get_bind(), checkfirst=True)
