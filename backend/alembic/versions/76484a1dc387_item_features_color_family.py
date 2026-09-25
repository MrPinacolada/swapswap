"""item_features (+ бэкфилл из moderation_meta) и item_interactions.color_family (план ленты, Ф3).

Три шага в одной миграции, как требует план:
1. колонки — новая таблица `item_features` и nullable `item_interactions.color_family` (её ALTER
   стоит последним в upgrade, чтобы не держать лок таблицы свайпов на время бэкфилла);
2. бэкфилл — признаки из `items.moderation_meta->'visual_attrs'` (+ `kids_gender`) и
   `items.size`, с защитой от мусора: значение вне словаря → NULL по своей оси, нечисловая
   уверенность → NULL, блок без единой валидной оси → «атрибутов нет». Правило то же, что у
   писателя `services/item_features.features_from` (тест держит их в согласии), только в SQL:
   ни одна строка не может уронить миграцию, поэтому try/except не нужен;
3. проверка count — сверка независимыми запросами (у каждой вещи с размером и с валидным
   цветом есть строка с ровно этими значениями; иначе миграция падает и откатывается) и отчёт
   покрытия ACTIVE взрослой одежды цветом с уверенностью ≥ 0,5 (план: < 95% — предупреждение
   в лог миграции, не падение: это сигнал запустить `backfill_neuro`, а не ошибка схемы).

Миграция аддитивная (новая таблица + nullable-колонка): старый код её не замечает, поэтому
синхронный выкат backend+worker НЕ нужен. Обратное направление (новый воркер раньше, чем API
накатил миграцию) закрыто в писателе: запись признаков идёт в savepoint и переживает «таблицы
нет», пропуски добирает фаза 5 `backfill_neuro`. Словари ниже — замороженная копия
`moderation._ATTR_FIELDS` / `KIDS_GENDERS` / `_KIDS_GENDER_ATOMICS` на 25.09 (миграция не
импортирует код приложения;
тест `test_migration_vocab_frozen_matches_code` ловит расхождение).

Revision ID: 76484a1dc387
Revises: c70f5045ac00
Create Date: 2026-09-25
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "76484a1dc387"
down_revision = "c70f5045ac00"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

_COLORS = (
    "BLACK", "WHITE", "GREY", "BEIGE", "BROWN", "RED", "PINK", "ORANGE", "YELLOW", "GREEN",
    "BLUE", "LIGHT_BLUE", "PURPLE", "DENIM", "METALLIC",
)  # fmt: skip
VOCAB: dict[str, tuple[str, ...]] = {
    "color_primary": (*_COLORS, "MULTI"),
    "color_secondary": _COLORS,
    "print": ("SOLID", "STRIPES", "CHECK", "FLORAL", "POLKA_DOT", "ANIMAL", "GRAPHIC", "ABSTRACT"),
    "fit": ("SLIM", "REGULAR", "LOOSE", "OVERSIZE"),
    "length": ("CROPPED", "SHORT", "MIDI", "LONG", "MAXI"),
    "silhouette": ("SKINNY", "STRAIGHT", "WIDE", "FLARE", "MOM", "A_LINE", "PENCIL", "PUFFY"),
    "material_look": (
        "DENIM", "KNIT", "LEATHER", "SUEDE", "FUR", "LACE", "SATIN", "QUILTED", "PLAIN",
    ),
}  # fmt: skip
STYLE_TAGS: tuple[str, ...] = ("CASUAL", "CLASSIC", "SPORTY", "ROMANTIC", "MINIMAL", "BOLD")
KIDS_GENDERS: tuple[str, ...] = ("GIRL", "BOY", "UNISEX", "UNCLEAR")
# Пол вещи держим только у детской одежды и обуви по ТЕКУЩЕЙ категории (как писатель).
KIDS_GENDER_ATOMICS: tuple[str, ...] = (
    "KIDS_TOPS", "KIDS_BOTTOMS", "KIDS_DRESSES", "KIDS_OUTERWEAR", "KIDS_FOOTWEAR",
    "KIDS_CLOTHING",
)  # fmt: skip
MAX_STYLE_TAGS = 2
MIN_CONFIDENCE = 0.5
FEATURES_VERSION = 1
ADULT_APPAREL_GROUPS: tuple[str, ...] = (
    "TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR", "UNDERWEAR_HOME", "SWIMWEAR",
)  # fmt: skip


def _arr(values: tuple[str, ...]) -> str:
    """Литерал text[] из замороженного словаря (значения — [A-Z_], экранирование не нужно)."""
    return "ARRAY[" + ", ".join(f"'{v}'" for v in values) + "]::text[]"


def _axis(name: str) -> str:
    return (
        f"CASE WHEN jsonb_typeof(va -> '{name}') = 'string' "
        f"AND va ->> '{name}' = ANY({_arr(VOCAB[name])}) THEN va ->> '{name}' END AS {name}"
    )


def _conf(key: str, alias: str) -> str:
    # Только JSON-число; через numeric, а не float8: гигантское число в мусорной мете
    # переполнило бы float8 и уронило миграцию, а numeric его просто зажмёт в 0..1.
    return (
        f"CASE WHEN jsonb_typeof(va -> '{key}') = 'number' "
        f"THEN LEAST(GREATEST((va ->> '{key}')::numeric, 0), 1)::float8 END AS {alias}"
    )


_AXES = tuple(VOCAB)

BACKFILL_SQL = (
    """
WITH src AS (
    SELECT i.id AS item_id,
           CASE WHEN jsonb_typeof(i.moderation_meta -> 'visual_attrs') = 'object'
                THEN i.moderation_meta -> 'visual_attrs' ELSE '{}'::jsonb END AS va,
           CASE WHEN jsonb_typeof(i.moderation_meta -> 'kids_gender') = 'string'
                 AND i.moderation_meta ->> 'kids_gender' = ANY(__KIDS__)
                 AND c.key = ANY(__KIDS_ATOMICS__)
                THEN i.moderation_meta ->> 'kids_gender' END AS kids_gender,
           i.size::text AS size_code
    FROM items i
    LEFT JOIN categories c ON c.id = i.category_id
),
axes AS (
    SELECT item_id, kids_gender, size_code,
           __AXES__,
           ARRAY(
               SELECT d.t FROM (
                   SELECT e.v #>> '{}' AS t, min(e.ord) AS ord
                   FROM jsonb_array_elements(
                       CASE WHEN jsonb_typeof(va -> 'style_tags') = 'array'
                            THEN va -> 'style_tags' ELSE '[]'::jsonb END
                   ) WITH ORDINALITY AS e(v, ord)
                   WHERE jsonb_typeof(e.v) = 'string' AND e.v #>> '{}' = ANY(__STYLES__)
                   GROUP BY 1
               ) d ORDER BY d.ord LIMIT __MAX_TAGS__
           )::varchar[] AS style_tags,
           __CONF__,
           __COLOR_CONF__
    FROM src
),
final AS (
    SELECT *,
           (__HAS_BLOCK__) AS has_block
    FROM axes
)
INSERT INTO item_features (
    item_id, color_primary, color_secondary, print, silhouette, fit, length, material_look,
    style_tags, warmth, kids_gender, size_code, attrs_confidence, color_confidence,
    low_confidence, source, version, updated_at
)
SELECT item_id, color_primary, color_secondary, print, silhouette, fit, length, material_look,
       style_tags, NULL, kids_gender, size_code,
       CASE WHEN has_block THEN raw_conf END,
       CASE WHEN color_primary IS NOT NULL
            THEN COALESCE(raw_color_conf, CASE WHEN has_block THEN raw_conf END) END,
       has_block AND (raw_conf IS NULL OR raw_conf < __MIN_CONF__),
       'migration', __VERSION__, now()
FROM final
WHERE has_block OR kids_gender IS NOT NULL OR size_code IS NOT NULL
""".replace("__KIDS__", _arr(KIDS_GENDERS))
    .replace("__KIDS_ATOMICS__", _arr(KIDS_GENDER_ATOMICS))
    .replace("__AXES__", ",\n           ".join(_axis(a) for a in _AXES))
    .replace("__STYLES__", _arr(STYLE_TAGS))
    .replace("__MAX_TAGS__", str(MAX_STYLE_TAGS))
    .replace("__CONF__", _conf("attrs_confidence", "raw_conf"))
    .replace("__COLOR_CONF__", _conf("color_confidence", "raw_color_conf"))
    .replace(
        "__HAS_BLOCK__",
        " OR ".join(f"{a} IS NOT NULL" for a in _AXES) + " OR cardinality(style_tags) > 0",
    )
    .replace("__MIN_CONF__", str(MIN_CONFIDENCE))
    .replace("__VERSION__", str(FEATURES_VERSION))
)

# Сверка независимыми запросами (не тем же CTE — иначе проверка тавтологична).
MISSING_SIZE_SQL = """
SELECT count(*) FROM items i
LEFT JOIN item_features f ON f.item_id = i.id
WHERE i.size IS NOT NULL AND (f.item_id IS NULL OR f.size_code IS DISTINCT FROM i.size::text)
"""
MISSING_COLOR_SQL = f"""
SELECT count(*) FROM items i
LEFT JOIN item_features f ON f.item_id = i.id
WHERE jsonb_typeof(i.moderation_meta -> 'visual_attrs') = 'object'
  AND jsonb_typeof(i.moderation_meta -> 'visual_attrs' -> 'color_primary') = 'string'
  AND i.moderation_meta -> 'visual_attrs' ->> 'color_primary' = ANY({_arr(VOCAB["color_primary"])})
  AND (f.item_id IS NULL
       OR f.color_primary IS DISTINCT FROM i.moderation_meta -> 'visual_attrs' ->> 'color_primary')
"""
COVERAGE_SQL = f"""
SELECT count(*) AS total,
       count(*) FILTER (
           WHERE f.color_primary IS NOT NULL AND f.color_confidence >= {MIN_CONFIDENCE}
       ) AS with_color
FROM items i
JOIN categories c ON c.id = i.category_id
LEFT JOIN item_features f ON f.item_id = i.id
WHERE i.status = 'ACTIVE' AND c.group_key = ANY({_arr(ADULT_APPAREL_GROUPS)})
"""


def check_backfill(conn: sa.Connection) -> tuple[int, int]:
    """Шаг 3. Падает, если сверка не сошлась; возвращает (total, with_color) покрытия."""
    missing_size = conn.execute(sa.text(MISSING_SIZE_SQL)).scalar_one()
    missing_color = conn.execute(sa.text(MISSING_COLOR_SQL)).scalar_one()
    if missing_size or missing_color:
        raise RuntimeError(
            f"item_features backfill mismatch: size={missing_size}, color={missing_color}"
        )
    total, with_color = conn.execute(sa.text(COVERAGE_SQL)).one()
    share = with_color / total if total else 1.0
    msg = f"item_features: ACTIVE взрослая одежда с цветом {with_color}/{total} ({share:.1%})"
    if share < 0.95:
        _log.warning("%s — ниже 95%%, добить: python -m app.scripts.backfill_neuro", msg)
    else:
        _log.info(msg)
    return int(total), int(with_color)


def upgrade() -> None:
    op.create_table(
        "item_features",
        sa.Column(
            "item_id",
            sa.BigInteger(),
            sa.ForeignKey("items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("color_primary", sa.String(20), nullable=True),
        sa.Column("color_secondary", sa.String(20), nullable=True),
        sa.Column("print", sa.String(20), nullable=True),
        sa.Column("silhouette", sa.String(20), nullable=True),
        sa.Column("fit", sa.String(20), nullable=True),
        sa.Column("length", sa.String(20), nullable=True),
        sa.Column("material_look", sa.String(20), nullable=True),
        sa.Column(
            "style_tags",
            postgresql.ARRAY(sa.String(20)),
            nullable=False,
            server_default=sa.text("'{}'::varchar[]"),
        ),
        sa.Column("warmth", sa.String(20), nullable=True),
        sa.Column("kids_gender", sa.String(10), nullable=True),
        sa.Column("size_code", sa.String(40), nullable=True),
        sa.Column("attrs_confidence", sa.Float(), nullable=True),
        sa.Column("color_confidence", sa.Float(), nullable=True),
        sa.Column("low_confidence", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    conn = op.get_bind()
    conn.execute(sa.text(BACKFILL_SQL))
    check_backfill(conn)
    # ALTER горячей таблицы свайпов — ПОСЛЕДНИМ шагом: ACCESS EXCLUSIVE держится до коммита
    # миграции, и стоя первым он блокировал бы запись свайпов на всё время бэкфилла.
    op.add_column("item_interactions", sa.Column("color_family", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("item_interactions", "color_family")
    op.drop_table("item_features")
