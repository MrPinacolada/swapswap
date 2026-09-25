"""Признаки вещи Даром: одна точка записи `item_features` (план ленты 25.09, Ф3).

Источник — то, что нейромодерация уже положила в `items.moderation_meta` (блок `visual_attrs`
§12.2 и ось `kids_gender`), плюс размер `items.size` (D-52). Функцию зовут:
- `moderation_service` — на каждом записанном вердикте (живой проход, быстрый текстовый проход,
  ручное одобрение), в той же транзакции, что и мета;
- `scripts/backfill_neuro.py` — после attrs-вызова и отдельной бесплатной фазой досинхронизации.

Миграция `76484a1dc387` переносит старые вещи тем же правилом, записанным в SQL; тест
`test_migration_backfill_matches_writer` держит два исполнения в согласии.

Правило записи (чистое и детерминированное, поэтому перезапись идемпотентна):
- каждая ось проверяется по закрытому словарю `moderation.py`; мусор → NULL по этой оси;
- стиль-теги: только известные, без повторов, не больше двух, в порядке модели;
- уверенность: только число (не строка, не bool), конечное, зажатое в 0..1;
- блок, в котором не осталось ни одной оси, — это «атрибутов нет», а не «все null»;
- `low_confidence` = есть блок И его уверенность не указана или < 0,5 (§12.2: такие признаки
  хранятся, но в ранжирование не идут);
- `color_confidence` — своя оценка цвета, если модель её дала, иначе оценка блока; без цвета NULL;
- `kids_gender` — только у вещи, чья ТЕКУЩАЯ категория — детская одежда или обувь
  (`moderation._KIDS_GENDER_ATOMICS`). Ключ в мете переживает проходы (мета мёржится), и без этой
  проверки пол, спрошенный у детского платья, остался бы на вещи, перенесённой правкой во
  взрослые «Платья» (D-107), — и утёк бы во взрослую линию;
- строки нет, если у вещи нет ни осей, ни пола, ни размера (прежняя строка удаляется).
"""

from __future__ import annotations

import logging
import math
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.enums import ItemSize
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.services.moderation import (
    _ATTR_ENUMS,
    _KIDS_GENDER_ATOMICS,
    _MAX_STYLE_TAGS,
    _STYLE_TAGS,
    KIDS_GENDERS,
)

_log = logging.getLogger(__name__)

# Версия словаря осей. Поднимается при смене enum'ов `_ATTR_FIELDS` / `KIDS_GENDERS`, чтобы
# читатели могли отличить разметку старым словарём.
ITEM_FEATURES_VERSION = 1

# §12.2: признаки с уверенностью ниже порога хранятся, но в агрегаты и скор не идут. Порог
# впечатан в строку (`low_confidence`), поэтому это константа контракта данных, а не ручка:
# его смена требует пересчёта строк (backfill_neuro --resync-features).
MIN_CONFIDENCE = 0.5

SOURCE_MODERATION = "moderation"
SOURCE_BACKFILL = "backfill"
SOURCE_MIGRATION = "migration"

_SIZE_CODES: frozenset[str] = frozenset(s.value for s in ItemSize)

# Взрослая одежда и обувь — знаменатель приёмки «≥ 95% ACTIVE с цветом» (план, Ф3).
ADULT_APPAREL_GROUPS: tuple[str, ...] = (
    "TOPS",
    "BOTTOMS",
    "DRESSES",
    "OUTERWEAR",
    "FOOTWEAR",
    "UNDERWEAR_HOME",
    "SWIMWEAR",
)


def _confidence(raw: Any) -> float | None:
    """Строгий разбор уверенности: только JSON-число. Строку «0.8» и `true` не принимаем — в
    миграции то же правило записано как `jsonb_typeof = 'number'`, и расхождение писателей
    дало бы разные строки для одной и той же меты."""
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    if isinstance(raw, int):
        # Целое зажимаем без float(): «1e400» из jsonb приходит сюда огромным int, и float()
        # на нём падает OverflowError — мусор в мете не должен ронять запись вердикта.
        return 1.0 if raw >= 1 else 0.0
    value = float(raw)
    if math.isnan(value):
        return None
    # ±inf зажимается, как в SQL-правиле миграции (numeric + LEAST/GREATEST сводят к 0..1).
    return max(0.0, min(value, 1.0))


def features_from(
    meta: dict[str, Any] | None, size: str | None, atomic: str | None = None
) -> dict[str, Any] | None:
    """Чистое отображение «мета + размер + текущий атомик → значения колонок». None — писать
    нечего. `atomic` нужен только оси `kids_gender`: без него (или у не-детской одежды) она NULL."""
    meta = meta if isinstance(meta, dict) else {}
    raw = meta.get("visual_attrs")
    block: dict[str, Any] = raw if isinstance(raw, dict) else {}

    axes: dict[str, str | None] = {}
    for name, allowed in _ATTR_ENUMS.items():
        value = block.get(name)
        axes[name] = value if isinstance(value, str) and value in allowed else None
    tags: list[str] = []
    raw_tags = block.get("style_tags")
    if isinstance(raw_tags, list):
        for tag in raw_tags:
            if isinstance(tag, str) and tag in _STYLE_TAGS and tag not in tags:
                tags.append(tag)
                if len(tags) >= _MAX_STYLE_TAGS:
                    break
    has_block = bool(tags) or any(axes.values())

    raw_kg = meta.get("kids_gender")
    kids_gender = (
        raw_kg
        if isinstance(raw_kg, str) and raw_kg in KIDS_GENDERS and atomic in _KIDS_GENDER_ATOMICS
        else None
    )
    size_code = size if isinstance(size, str) and size in _SIZE_CODES else None

    if not has_block and kids_gender is None and size_code is None:
        return None

    conf = _confidence(block.get("attrs_confidence")) if has_block else None
    color_conf: float | None = None
    if axes["color_primary"] is not None:
        own = _confidence(block.get("color_confidence"))
        color_conf = own if own is not None else conf
    return {
        "color_primary": axes["color_primary"],
        "color_secondary": axes["color_secondary"],
        "print": axes["print"],
        "silhouette": axes["silhouette"],
        "fit": axes["fit"],
        "length": axes["length"],
        "material_look": axes["material_look"],
        "style_tags": tags,
        "warmth": None,  # модерация Даром утепление не размечает (см. модель)
        "kids_gender": kids_gender,
        "size_code": size_code,
        "attrs_confidence": conf,
        "color_confidence": color_conf,
        "low_confidence": has_block and (conf is None or conf < MIN_CONFIDENCE),
    }


async def write_item_features(
    session: AsyncSession, item: Item, *, source: str
) -> dict[str, Any] | None:
    """Единственный писатель `item_features`: пересчитать строку вещи из её текущей меты и
    размера и записать (upsert) или удалить, если писать нечего. Вызывается внутри транзакции
    вызывающего — отдельного коммита нет, признаки едут вместе с метой.

    Запись идёт в SAVEPOINT и переживает ровно одну ошибку — «таблицы нет» (42P01). Миграции
    катит только API (docker/start-api.sh), воркер — нет: если образ воркера с этим кодом
    поднимется раньше, чем API накатит `76484a1dc387`, без savepoint'а падала бы вся транзакция
    вердикта — уже оплаченный вызов модели, повтор ARQ и вещь, висящая в PENDING. Пропущенные
    строки потом добирает бесплатная фаза 5 `backfill_neuro`. Любая другая ошибка летит дальше."""
    size = item.size.value if item.size is not None else None
    atomic = await session.scalar(select(Category.key).where(Category.id == item.category_id))
    values = features_from(item.moderation_meta, size, atomic)
    try:
        async with session.begin_nested():
            if values is None:
                await session.execute(delete(ItemFeatures).where(ItemFeatures.item_id == item.id))
                return None
            row = {**values, "source": source, "version": ITEM_FEATURES_VERSION}
            stmt = pg_insert(ItemFeatures).values(item_id=item.id, **row)
            stmt = stmt.on_conflict_do_update(
                index_elements=[ItemFeatures.item_id],
                set_={**{k: stmt.excluded[k] for k in row}, "updated_at": func.now()},
            )
            await session.execute(stmt)
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        _log.warning("item_features: таблицы ещё нет (миграция не накатана), item %s", item.id)
        return None
    return values


def usable_color_clause() -> ColumnElement[bool]:
    """Цвет, которому можно верить (§12.2): есть семья и её уверенность ≥ порога."""
    return and_(
        ItemFeatures.color_primary.is_not(None),
        ItemFeatures.color_confidence >= MIN_CONFIDENCE,
    )


async def color_family_of(session: AsyncSession, item_id: int) -> str | None:
    """Семья цвета вещи для снимка в `item_interactions.color_family`. None — цвета нет или он
    неуверенный: в журнале решений неуверенный цвет хуже пустоты, его потом не отличить."""
    return await session.scalar(
        select(ItemFeatures.color_primary).where(
            ItemFeatures.item_id == item_id, usable_color_clause()
        )
    )
