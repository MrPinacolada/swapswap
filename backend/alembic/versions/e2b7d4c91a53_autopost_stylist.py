"""Стилист автопостинга (спека tg-autopost §13): факт токенов у `feature_usage` и `{{mood}}` в
двух стартовых шаблонах образа.

Отдельная ревизия, а не правка `c5e1a9f3d7b2`: та уже в main и могла примениться на проде и
деве, а применённую миграцию Alembic второй раз не исполняет (ревью 07.10, оба рецензента).

1. `feature_usage.input_tokens` / `output_tokens` (nullable, без дефолта): строка «Стилист
   автопостинга» в «Деньгах» считается по факту токенов, а не «за раз»; у прочих фич NULL.
2. Шаблоны «Образ дня 2» и «Образ дня 5» получают `{{mood}}` первой строкой (§13.4) — ТОЛЬКО если
   тело всё ещё равно сиду `c5e1a9f3d7b2`: правку модератора из CRM миграция не трогает. Откат
   возвращает прежние тела там, где тело равно новому; шаг идемпотентен в обе стороны.

Revision ID: e2b7d4c91a53
Revises: c5e1a9f3d7b2
Create Date: 2026-10-07
"""

from __future__ import annotations

from collections.abc import Iterable

import sqlalchemy as sa
from alembic import op

revision = "e2b7d4c91a53"
down_revision = "c5e1a9f3d7b2"
branch_labels = None
depends_on = None

#: Имя шаблона → (тело из сида `c5e1a9f3d7b2`, тело с `{{mood}}`). Старые тела — буква в букву
#: как в `SEED_TEMPLATES` той ревизии (тест `test_stylist_migration_matches_seed`).
MOOD_BODIES: dict[str, tuple[str, str]] = {
    "Образ дня 2": (
        "{{temps}}. По прогнозу {{weather}}, так что сегодня {{items}}.",
        "{{mood}}\n{{temps}}. По прогнозу {{weather}}, так что сегодня {{items}}.",
    ),
    "Образ дня 5": (
        "Утро, {{temps}}. Под такую погоду мы бы выбрали {{items}}.",
        "{{mood}}\nУтро, {{temps}}. Под такую погоду мы бы выбрали {{items}}.",
    ),
}

_templates = sa.table(
    "autopost_text_templates",
    sa.column("kind", sa.String),
    sa.column("name", sa.String),
    sa.column("body", sa.Text),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def with_mood(seeds: Iterable[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Сид `c5e1a9f3d7b2` в состоянии ПОСЛЕ этой ревизии — для тестов, которые сидят шаблоны
    руками: та же подмена, что делает `upgrade`, тем же условием «тело равно старому»."""
    out: list[tuple[str, str, str]] = []
    for kind, name, body in seeds:
        pair = MOOD_BODIES.get(name)
        if kind == "daily_look" and pair is not None and body == pair[0]:
            body = pair[1]
        out.append((kind, name, body))
    return out


def _swap_bodies(*, src: int, dst: int) -> None:
    for name, pair in MOOD_BODIES.items():
        op.execute(
            _templates.update()
            .where(
                _templates.c.kind == "daily_look",
                _templates.c.name == name,
                _templates.c.body == pair[src],
            )
            .values(body=pair[dst], updated_at=sa.func.now())
        )


def upgrade() -> None:
    # §13.5: факт токенов вызова стилиста. Nullable, без дефолта: у прочих фич цена «за раз».
    op.add_column("feature_usage", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("feature_usage", sa.Column("output_tokens", sa.Integer(), nullable=True))
    # §13.4: `{{mood}}` первой строкой у шаблонов 2 и 5 — только где тело ещё из сида.
    _swap_bodies(src=0, dst=1)


def downgrade() -> None:
    _swap_bodies(src=1, dst=0)
    op.drop_column("feature_usage", "output_tokens")
    op.drop_column("feature_usage", "input_tokens")
