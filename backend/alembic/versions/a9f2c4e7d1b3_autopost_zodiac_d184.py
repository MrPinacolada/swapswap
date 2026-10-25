"""Образы по знакам зодиака: рубрика канала рядом с образом дня (D-184, спека tg-autopost §18).

Поверх `d8a1f3c6e2b7`. Константы CHECK и условий частичных индексов берутся из
`app.models.autopost` (alembic и так импортирует `app.models` ради метаданных): модель и
миграция держат одну строку, тест сверяет их с базой.

1. CHECK `kind` в трёх таблицах расширяется до `('daily_look', 'deal_done', 'zodiac_look')`.
2. `autopost_posts.sign` (12 ключей или NULL) и `occasion` (`season` | `weekly` | `manual` | NULL);
   `post_looks.sign`; `autopost_text_templates.occasion` (`season` только у `zodiac_look`).
3. Индексы: `uq_autopost_posts_zodiac_live_sign` (один живой пост на знак),
   `uq_autopost_posts_zodiac_day` (один автоматический пост рубрики в день),
   `ix_autopost_posts_sign (sign, id)`.
4. Сид трёх шаблонов текста `zodiac_look` (один `occasion='season'`; тексты владельца 16.10),
   вставка только если шаблонов этого вида ещё нет.

Откат: строки вида `zodiac_look` из трёх таблиц (и образы рубрики из `post_looks`) удаляются,
CHECK возвращаются к двум видам, колонки и индексы снимаются.

Revision ID: a9f2c4e7d1b3
Revises: d8a1f3c6e2b7
Create Date: 2026-10-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.autopost import (
    OCCASION_CHECK,
    SIGN_CHECK,
    TEMPLATE_OCCASION_CHECK,
    ZODIAC_DAY_WHERE,
    ZODIAC_LIVE_SIGN_WHERE,
)

revision = "a9f2c4e7d1b3"
down_revision = "d8a1f3c6e2b7"
branch_labels = None
depends_on = None

_OLD_KIND_CHECK = "kind IN ('daily_look', 'deal_done')"
#: Значение на момент этой миграции. Литералом, а не импортом из модели: m20 (выпил Даром) убрала
#: `deal_done` из модели, а прошлые миграции на чистой базе обязаны давать прежнюю схему.
KIND_CHECK = "kind IN ('daily_look', 'deal_done', 'zodiac_look')"
_KIND_TABLES = ("autopost_text_templates", "autopost_creative_templates", "autopost_posts")

#: Стартовые шаблоны рубрики (владелец 16.10, контент-гейт): (name, occasion, body).
#: `{{sign_dates}}` после перевода строки подставится с заглавной («С 23 октября по 21 ноября.»).
SEED_TEMPLATES: tuple[tuple[str, str | None, str], ...] = (
    (
        "Знак: сезон 1",
        "season",
        "<b>Сезон {{sign_gen}}</b>\n"
        "{{sign_dates}}.\n"
        "{{archetype}}\n"
        "Вещи на каждый день, которые сочетаются со всем, что уже есть в шкафу.",
    ),
    (
        "Знак 1",
        None,
        "<b>Образ для {{sign_gen}}</b> · {{sign_dates}}\n"
        "{{archetype}}\n"
        "В образе: {{items}}.\n"
        "{{temps}}, {{weather}}.",
    ),
    (
        "Знак 2",
        None,
        "{{mood}}\n"
        "<b>Образ для {{sign_gen}}</b>, {{sign_dates}}.\n"
        "{{archetype}}\n"
        "В образе: {{items}}. {{temps}}.",
    ),
)

_templates = sa.table(
    "autopost_text_templates",
    sa.column("kind", sa.String),
    sa.column("name", sa.String),
    sa.column("body", sa.Text),
    sa.column("occasion", sa.String),
)


def _swap_kind_check(check: str) -> None:
    for table in _KIND_TABLES:
        name = f"ck_{table}_kind"
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, check)


def upgrade() -> None:
    _swap_kind_check(KIND_CHECK)

    op.add_column("autopost_posts", sa.Column("sign", sa.String(16), nullable=True))
    op.add_column("autopost_posts", sa.Column("occasion", sa.String(8), nullable=True))
    op.add_column("post_looks", sa.Column("sign", sa.String(16), nullable=True))
    op.add_column("autopost_text_templates", sa.Column("occasion", sa.String(8), nullable=True))
    op.create_check_constraint("ck_autopost_posts_sign", "autopost_posts", SIGN_CHECK)
    op.create_check_constraint("ck_autopost_posts_occasion", "autopost_posts", OCCASION_CHECK)
    op.create_check_constraint("ck_post_looks_sign", "post_looks", SIGN_CHECK)
    op.create_check_constraint(
        "ck_autopost_text_templates_occasion", "autopost_text_templates", TEMPLATE_OCCASION_CHECK
    )
    op.create_index(
        "uq_autopost_posts_zodiac_live_sign",
        "autopost_posts",
        ["sign"],
        unique=True,
        postgresql_where=sa.text(ZODIAC_LIVE_SIGN_WHERE),
    )
    op.create_index(
        "uq_autopost_posts_zodiac_day",
        "autopost_posts",
        ["for_date"],
        unique=True,
        postgresql_where=sa.text(ZODIAC_DAY_WHERE),
    )
    op.create_index("ix_autopost_posts_sign", "autopost_posts", ["sign", "id"])

    # Сид только в пустой вид: повторный прогон на базе, где шаблоны уже правили в CRM, их не трогает.
    bind = op.get_bind()
    existing = bind.execute(
        sa.select(sa.func.count()).select_from(_templates).where(_templates.c.kind == "zodiac_look")
    ).scalar()
    if not existing:
        op.bulk_insert(
            _templates,
            [
                {"kind": "zodiac_look", "name": name, "body": body, "occasion": occasion}
                for name, occasion, body in SEED_TEMPLATES
            ],
        )


def downgrade() -> None:
    op.execute("DELETE FROM autopost_posts WHERE kind = 'zodiac_look'")
    op.execute("DELETE FROM post_looks WHERE sign IS NOT NULL")
    op.execute("DELETE FROM autopost_text_templates WHERE kind = 'zodiac_look'")
    op.execute("DELETE FROM autopost_creative_templates WHERE kind = 'zodiac_look'")
    op.drop_index("ix_autopost_posts_sign", table_name="autopost_posts")
    op.drop_index("uq_autopost_posts_zodiac_day", table_name="autopost_posts")
    op.drop_index("uq_autopost_posts_zodiac_live_sign", table_name="autopost_posts")
    op.drop_constraint(
        "ck_autopost_text_templates_occasion", "autopost_text_templates", type_="check"
    )
    op.drop_constraint("ck_post_looks_sign", "post_looks", type_="check")
    op.drop_constraint("ck_autopost_posts_occasion", "autopost_posts", type_="check")
    op.drop_constraint("ck_autopost_posts_sign", "autopost_posts", type_="check")
    op.drop_column("autopost_text_templates", "occasion")
    op.drop_column("post_looks", "sign")
    op.drop_column("autopost_posts", "occasion")
    op.drop_column("autopost_posts", "sign")
    _swap_kind_check(_OLD_KIND_CHECK)
