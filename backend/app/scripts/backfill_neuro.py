"""Единый полный бэкфилл нейро-данных по всем вещам БД (вырос из backfill_visual_attrs.py).

Четыре фазы, одна команда:

1. **Item (лента)** в живых статусах без `visual_attrs` → attrs-only вызов Haiku (§12.2), блок
   в `moderation_meta['visual_attrs']` — ровно прежний backfill_visual_attrs.
2. **WardrobeItem OWN** без нейро-блока → ПОЛНЫЙ vision-детект по `original_photo_key` тем же
   трактом, что живой `services/vision_detect.py` (группа + атомик + утепление + девять осей
   ОДНИМ вызовом; промпт/тул/модель — импорт оттуда, не копия). Заполняются ТОЛЬКО NULL-поля:
   юзерские и прежде-детектные значения не перетираются никогда.
3. **SQL-снапшот** свежих блоков из `item.moderation_meta` в FEED-копии гардероба
   (`wardrobe_items.visual_attrs`), без вызовов — как `add_feed_item`.
4. **SQL-дефолты утепления**: всем wardrobe-вещам с `category_key NOT NULL` и `warmth IS NULL`
   проставляется `weather_score.default_warmth(category_key)` — Python-функция и есть источник
   правды таблицы, копий значений здесь нет (FR-1.3: живой vision-warmth сильнее, дефолт — добор).
5. **item_features** (план ленты 25.09, Ф3): бесплатная синхронизация строк признаков из уже
   лежащей меты тем же писателем, что у модерации (`--resync-features` — пересчитать все), и
   строка покрытия «ACTIVE взрослая одежда с цветом» — критерий приёмки ≥ 95%. Фаза 1 пишет
   признаки сразу после ответа модели.

Запуск — руками из терминала backend-контейнера (Coolify, WORKDIR /app), env тот же, что у
бэкенда (боевому прогону нужен живой NEURO_API_KEY):

    python -m app.scripts.backfill_neuro --estimate       # объём и цена по фазам, ноль вызовов
    python -m app.scripts.backfill_neuro --limit 500      # боевой прогон (лимит на фазы 1+2)

Трансграничка (152-ФЗ): фото вещей ленты УЖЕ уходили тому же зарубежному провайдеру при
модерации (D-05), OWN-фото гардероба ходят ему же при живом детекте — скрипт повторяет ровно эти
передачи. Запрет ретро-прогона OWN-вещей (D-126) ОТМЕНЁН владельцем 2026-08-29 («напиши скрипт
который полностью забекфилит все вещи в бд»): прод-диагностика показала шкафы из слепых
camera-OWN вещей (category_key=None, warmth=None), которым оси открытости B-77 не за что
зацепиться — «шорты при +5 = в этом норм». Гейт Цели 4 при этом СОХРАНЁН: OWN-вещи юзеров без
`trans_border_consent` не отправляются вовсе (то же правило, что у живого /vision/detect) и
считаются в сводке отдельной строкой.

Гейт-прогон 2026-08-30 (HIGH): тот же гейт согласия — И гейт «владелец не удалился» — теперь
стоит и на ФАЗЕ 1. Раньше его там не было вовсе, а оговорка «фото ленты уже уходили провайдеру»
покрывает не всех: у юзера без Цели 4 зарубежная модерация не бежала, и бэкфилл стал бы для него
ПЕРВОЙ трансграничной передачей; у ушедшего аккаунта удаление и есть отзыв согласия, а вещи его
живут в ACTIVE до разового добора (`close_orphan_items.py`). См. `_item_filter`.

Идемпотентность (повторный прогон не жжёт деньги повторно):

- Item: маркер «спросили — модель промолчала» = пустой dict под ключом `visual_attrs` в мете.
  Штатный писатель (`moderation_service._audit_meta`) пишет ключ только при непустом блоке, так
  что голый `{}` читается однозначно; скип-предикат смотрит на НАЛИЧИЕ ключа.
- WardrobeItem: та же конвенция в колонке `visual_attrs` — блок ЛИБО `{}`-маркер. Non-NULL
  значит «полный вопрос этой вещи уже задавали»: живой детект после §12.2 спрашивает ВСЕ оси
  одним вызовом (B-77 этап 2 и §12.2 выехали одной волной 2026-08-28), и повторный вызов дал бы
  тот же детерминированный ответ. Поэтому предикат фазы 2 — «блока нет» (SQL NULL ЛИБО JSON
  null, см. `_no_wardrobe_block`): он автоматически покрывает «category_key IS NULL ИЛИ warmth
  IS NULL» у никогда не спрошенных, а дыры «атомик есть, тепла нет» у уже спрошенных закрывает
  бесплатная фаза 4.
- Refusal модели → маркер (отказ детерминирован, повтор жжёт деньги на тот же ответ);
  транзиентные ошибки (сеть/S3/флейк форс-тула) НЕ помечаются — их дочистит следующий прогон;
  URL-фото (dev-сид) → скип с логом, без пометки.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

import httpx
from sqlalchemy import ColumnElement, CursorResult, exists, func, literal, or_, select, update
from sqlalchemy import cast as cast_sql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.egress import foreign_client
from app.models.category import Category
from app.models.enums import ItemStatus, WardrobeSourceType, WardrobeWarmth
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.account_service import owner_deleted_clause
from app.services.category_service import ATOMIC_TO_GROUP
from app.services.item_features import (
    ADULT_APPAREL_GROUPS,
    SOURCE_BACKFILL,
    usable_color_clause,
    write_item_features,
)
from app.services.moderation import (
    _ATTR_PROMPT,
    _GROUP_KEYS,
    _TEXT_MODEL,
    _extract_tool_input,
    anthropic_base,
    attr_props_anthropic,
    parse_visual_attrs,
)
from app.services.storage import StorageProvider, make_storage
from app.services.vision_detect import _DETECT_PROMPT, _DETECT_TOOL, _WARMTH_KEYS
from app.services.weather_score import default_warmth

_log = logging.getLogger("swap.backfill_neuro")

# Сток, который ещё увидят люди: лента (ACTIVE), решает отдающий (PENDING_ACCEPTANCE), ждёт
# передачи (RESERVED). Терминальные и модерационные статусы не бэкфиллим — деньги за атрибуты,
# которые никто не прочитает.
_LIVE_STATUSES: tuple[ItemStatus, ...] = (
    ItemStatus.ACTIVE,
    ItemStatus.PENDING_ACCEPTANCE,
    ItemStatus.RESERVED,
)

# МАРКЕР «прошли без атрибутов» — пустой dict под ключом/в колонке `visual_attrs` (см. шапку).
# На запись всегда копируется (`dict(_EMPTY_MARKER)`) — общий mutable-объект в ORM-строках не
# нужен даже теоретически.
_EMPTY_MARKER: dict[str, Any] = {}

# §12.2: ОДИН источник осей на все вызовы — тул выводится из `attr_props_anthropic()`, как в
# vision_detect, а не переписывается здесь руками.
_ATTR_PROPS: dict[str, dict[str, Any]] = attr_props_anthropic()

_ATTRS_TOOL: dict[str, Any] = {
    "name": "report_visual_attrs",
    "description": "Визуальные атрибуты вещи по фото.",
    "input_schema": {
        "type": "object",
        "properties": dict(_ATTR_PROPS),
        # Обязательные, но nullable — приём vision_detect: необязательное поле форс-тул молча
        # пропускает, и блок заполнялся бы через раз. Ответ «не видно» — это null.
        "required": list(_ATTR_PROPS),
    },
}

# Минимальный промпт фазы 1: только атрибуты, никакой модерации/категорий — вердикт по этим
# вещам давно вынесен. Довесок `_ATTR_PROMPT` общий с обоими штатными вызовами (одна система
# координат, та же доктрина «пусто дешевле ошибки»).
_ATTRS_PROMPT = (
    "На фото — б/у вещь (одежда, обувь или аксессуар), которую отдают в приложении. Категорию, "
    "состояние и допустимость оценивать НЕ нужно — только опиши внешний вид главной вещи.\n"
    + _ATTR_PROMPT
    + "Отвечай только через инструмент."
)

# Оценка цены одного вызова (Haiku 4.5: $1/M input, $5/M output). Вход ≈ одно фото ≤1200px
# (~1.5–2.5k токенов, у Anthropic ≈ w·h/750) + промпт со схемой тула; выход ≤ ~150 токенов.
# Полный детект (фаза 2) дороже attrs-only на таксономию/тепло-шкалу в промпте — оба с запасом.
# Модель — флаг --model, дефолт Sonnet (owner 2026-08-29: «давай соннет конечно»): бэкфилл
# разовый, латентность не важна, а чинит он погодные оси — качество дороже пары долларов.
# Haiku оставлен дешёвым вариантом на случай гигантских объёмов.
_MODEL_IDS: dict[str, str] = {"sonnet": "claude-sonnet-5", "haiku": _TEXT_MODEL}
# Цена за вызов (attrs, detect): вход ~2-3k фото-токенов доминирует; Haiku $1/$5, Sonnet $2/$10.
_EST_USD: dict[str, tuple[float, float]] = {"haiku": (0.004, 0.005), "sonnet": (0.008, 0.010)}
_active_model = "sonnet"


def _model_id() -> str:
    return _MODEL_IDS[_active_model]


def _est_attrs_usd() -> float:
    return _EST_USD[_active_model][0]


def _est_detect_usd() -> float:
    return _EST_USD[_active_model][1]


@dataclass
class BackfillSummary:
    # Фаза 1 — Item (лента) без visual_attrs.
    items_candidates: int = 0  # сколько подпадает всего (без учёта --limit)
    items_processed: int = 0  # блок записан (включая пустой маркер)
    items_empty: int = 0  # из processed: модель промолчала → маркер `{}`
    items_skipped_url: int = 0  # dev-сид держит URL вместо S3-ключа — известный класс, скип
    items_errors: int = 0  # транзиентные падения — добьёт следующий прогон
    # Фаза 2 — WardrobeItem OWN без нейро-блока (полный детект).
    own_candidates: int = 0
    own_no_consent: int = 0  # OWN-вещей скипнуто из-за отсутствия Цели 4 у владельца шкафа
    own_processed: int = 0
    own_empty: int = 0
    own_group_filled: int = 0
    own_cat_filled: int = 0
    own_warmth_filled: int = 0
    own_skipped_url: int = 0
    own_errors: int = 0
    # Фаза 3 — SQL-снапшот FEED-копий.
    feed_pending: int = 0  # копий с NULL, ждущих снапшота (на момент старта)
    feed_updated: int = 0
    # Фаза 4 — SQL-дефолты утепления по атомику.
    warmth_pending: int = 0  # строк, которым дефолт реально положен (у атомика он есть)
    warmth_updated: int = 0
    # Фаза 5 — синхронизация item_features (план ленты 25.09, Ф3), без вызовов.
    features_pending: int = 0  # вещей с атрибутами/размером, у которых строки признаков нет
    features_written: int = 0
    # Покрытие приёмки Ф3: ACTIVE взрослая одежда с цветом уверенностью ≥ 0,5.
    coverage_total: int = 0
    coverage_with_color: int = 0
    est_cost_usd: float = 0.0


def _item_filter() -> tuple[ColumnElement[bool], ...]:
    """Фаза 1: живой сток без блока атрибутов. `meta -> 'visual_attrs' IS NULL` покрывает разом
    и NULL-мету, и отсутствие ключа; маркер `{}` даёт non-NULL → скип в любом виде.

    Два ГЕЙТА ВЛАДЕЛЬЦА, добавлены гейт-прогоном 2026-08-30 (HIGH). До них фильтр смотрел только
    на статус и предикат меты — и фаза 1 отправляла за рубеж фото вещей людей, которые ушли или
    трансграничку не разрешали, хотя у фазы 2 такой гейт был с самого начала.

    · `~owner_deleted_clause` — вещи ушедших живут в ACTIVE (ровно ради этого написан соседний
      `close_orphan_items.py`), а по политике удаление аккаунта = отзыв согласия. Отправить их
      фото провайдеру значит обработать ПД человека, который обработку прекратил.
    · `trans_border_consent` владельца — симметрично `_own_filter`. Оговорка в шапке про «фото
      ленты УЖЕ уходили тому же провайдеру при модерации» покрывает только тех, кто согласие
      дал: до Цели 4 модерация зарубежным провайдером у них не бежала, и ретро-прогон стал бы
      ПЕРВОЙ передачей.

    Форма — коррелированный EXISTS, а не join: у фазы 1 два call-site (счётчик `--estimate` и
    выборка строк), и оба ходят по голому `Item` без `users`. Join пришлось бы добавить в оба,
    EXISTS работает как есть.
    """
    return (
        Item.status.in_(_LIVE_STATUSES),
        Item.moderation_meta["visual_attrs"].is_(None),
        ~owner_deleted_clause(Item.owner_id),
        exists().where((User.id == Item.owner_id) & User.trans_border_consent.is_(True)),
    )


def _no_wardrobe_block() -> ColumnElement[bool]:
    """«Блока нет» у wardrobe-вещи — в ОБЕИХ формах пустоты. SQL NULL — колонка не писалась
    (вещь до §12.2). JSON `null` — штатные писатели кладут `clean_attrs or None`, а явный None
    в JSONB-колонке без `none_as_null` уезжает как `'null'::jsonb`, и голый `IS NULL` его НЕ
    видит — то есть мимо предиката прошли бы ровно целевые camera-OWN вещи с пустым эхом
    детекта (поймано тестом, воспроизводящим прод-запись)."""
    return or_(
        WardrobeItem.visual_attrs.is_(None),
        func.jsonb_typeof(WardrobeItem.visual_attrs) == "null",
    )


def _own_filter(*, consent: bool = True) -> tuple[ColumnElement[bool], ...]:
    """Фаза 2: OWN-вещи, которым полный вопрос ещё не задавали (см. шапку — непустая колонка,
    блок или маркер, значит «спрошено»). Запрос обязан идти с join на User."""
    return (
        WardrobeItem.source_type == WardrobeSourceType.OWN,
        _no_wardrobe_block(),
        User.trans_border_consent.is_(True) if consent else User.trans_border_consent.is_(False),
    )


def _feed_snapshot_filter() -> tuple[ColumnElement[bool], ...]:
    """Фаза 3: FEED-копии без блока, у источника которых блок в мете уже есть."""
    return (
        WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
        _no_wardrobe_block(),
        Item.moderation_meta["visual_attrs"].is_not(None),
    )


# ── нейро-вызовы (общая плумбинг-обвязка с moderation/vision_detect) ─────────────────────────


async def _call_anthropic(
    settings: Settings, tool: dict[str, Any], prompt: str, image_b64: str, mime: str
) -> dict[str, Any] | None:
    """Один форс-тул вызов выбранной модели (--model; `foreign_client`, `anthropic_base` — тот же
    тракт, что штатные вызовы). Возвращает СЫРОЙ tool-payload; `{}` при refusal (отказ
    детерминирован — повтор жжёт деньги на тот же ответ, см. AnthropicModerationProvider);
    None при транзиентной ошибке (вещь НЕ помечается, добьёт следующий прогон)."""
    body = {
        "model": _model_id(),
        # Прецедент vision_detect (§12.2): обрезанный по лимиту tool_use не парсится ВООБЩЕ,
        # экономия десятка токенов здесь теряет весь вызов.
        "max_tokens": 400,
        "tools": [tool],
        "tool_choice": {"type": "tool", "name": tool["name"]},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": mime, "data": image_b64},
                    },
                ],
            }
        ],
    }
    headers = {
        "x-api-key": settings.neuro_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    endpoint = anthropic_base(settings)
    try:
        # Таймаут нейро-модерации, не UX-детекта: скрипту спешить некуда, а короткий UX-таймаут
        # превращал бы медленные (большие) кадры в вечные «транзиенты».
        async with foreign_client(settings.neuro_timeout_sec) as client:
            resp = await client.post(f"{endpoint}/v1/messages", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:  # ValueError покрывает JSONDecodeError
        _log.warning("neuro call failed: %s", exc)
        return None
    if data.get("stop_reason") == "refusal":
        return {}
    payload = _extract_tool_input(data)
    if payload is None:
        return None  # флейк форс-тула — стоит повторить следующим прогоном
    return payload


async def call_attrs_anthropic(
    settings: Settings, image_b64: str, mime: str
) -> dict[str, Any] | None:
    """Фаза 1: attrs-only вызов. Возвращает провалидированный `parse_visual_attrs`-блок (может
    быть пустым `{}` — ставим маркер) либо None при транзиенте."""
    payload = await _call_anthropic(settings, _ATTRS_TOOL, _ATTRS_PROMPT, image_b64, mime)
    if payload is None:
        return None
    return parse_visual_attrs(payload)


async def call_detect_anthropic(
    settings: Settings, image_b64: str, mime: str
) -> dict[str, Any] | None:
    """Фаза 2: полный детект — промпт и тул ЖИВОГО vision_detect (без кастомных полок D-94 и
    category_hint: бэкфиллу нужны группа/атомик/тепло/оси, не UX-префилл). Возвращает СЫРОЙ
    payload — валидация по полям на стороне применения (гейт FR-5.2 там смотрит на группу
    САМОЙ вещи, а не детектную, поэтому парсинг провайдера здесь не переиспользовать)."""
    return await _call_anthropic(settings, _DETECT_TOOL, _DETECT_PROMPT, image_b64, mime)


NeuroCall = Callable[[Settings, str, str], Awaitable[dict[str, Any] | None]]


# ── чтение кадра ─────────────────────────────────────────────────────────────────────────────


def _pick_photo(photos: list[str], meta: dict[str, Any] | None) -> str:
    """Лучший кадр Item: `best_tryon_photo_index` из вердикта модерации (вещь видна целиком),
    иначе кадр 0 — обложка, её видят в ленте."""
    idx = (meta or {}).get("best_tryon_photo_index")
    if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(photos):
        return photos[idx]
    return photos[0]


def _mime_for(key: str) -> str:
    return "image/png" if key.lower().endswith(".png") else "image/jpeg"


async def _read_photo(storage: StorageProvider, key: str, label: str) -> bytes | None:
    """Байты кадра из S3 — тем же путём, что `moderation._read_images`, включая один ретрай:
    блип чтения — самый дешёвый транзиент (ноль LLM-токенов)."""
    for attempt in (1, 2):
        try:
            return await storage.get(key)
        except Exception:  # noqa: BLE001 — битый/вычищенный ключ или блип S3: ретрай, потом скип
            if attempt == 1:
                await asyncio.sleep(0.3)
    _log.warning("backfill: could not read photo %s for %s", key, label)
    return None


# ── фаза 1: Item (лента) ─────────────────────────────────────────────────────────────────────


async def _items_pass(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    summary: BackfillSummary,
    *,
    limit: int,
    sleep_sec: float,
    call: NeuroCall,
) -> int:
    """По одному вызову на вещь-кандидата, каждая вещь коммитится отдельно — упавший посреди
    прогона скрипт не теряет оплаченных ответов, а рестарт продолжает с недоделанных.
    Возвращает число сделанных вызовов (бюджет --limit общий с фазой 2)."""
    async with sm() as session:
        rows = (
            await session.execute(
                select(Item.id, Item.photos, Item.moderation_meta)
                .where(*_item_filter())
                .order_by(Item.id)
                .limit(limit)
            )
        ).all()

    calls = 0
    for item_id, photos, meta in rows:
        if not photos:
            summary.items_errors += 1
            _log.warning("backfill: item %s has no photos", item_id)
            continue
        key = _pick_photo(list(photos), meta)
        if key.startswith(("http://", "https://")):
            # Известный класс: dev-сид держит Unsplash-URL вместо S3-ключа. За чужим CDN не
            # ходим — скип с логом; прод сюда не попадает (там фото всегда ключи).
            summary.items_skipped_url += 1
            _log.info("backfill: item %s photo is a URL (dev seed) → skip", item_id)
            continue
        raw = await _read_photo(storage, key, f"item {item_id}")
        if raw is None:
            summary.items_errors += 1
            continue

        if calls:
            # Троттлинг МЕЖДУ вызовами: не долбим провайдера и держимся ниже rate-limit'ов.
            await asyncio.sleep(sleep_sec)
        calls += 1
        # Вызов — ВНЕ БД-транзакции: держать её открытой на секунды сетевого вызова незачем,
        # а упавший вызов не должен ничего откатывать.
        attrs = await call(settings, base64.b64encode(raw).decode(), _mime_for(key))
        if attrs is None:
            summary.items_errors += 1
            continue

        async with sm() as session, session.begin():
            # FOR UPDATE: ремодерация пишет мету под тем же локом строки (`_apply_verdict`), и
            # без него вердикт, закоммиченный между чтением и записью здесь, затирался бы
            # старой метой, а признаки — вместе с ней.
            item = await session.get(Item, item_id, with_for_update=True)
            if item is None:
                continue
            live_meta = item.moderation_meta or {}
            if "visual_attrs" in live_meta:
                continue  # гонка с ремодерацией/повторным прогоном — их блок главнее
            # Новый dict, не мутация на месте: JSONB-колонка без MutableDict не видит in-place
            # правок, и апдейт молча бы не уехал.
            item.moderation_meta = {**live_meta, "visual_attrs": attrs or dict(_EMPTY_MARKER)}
            # План ленты 25.09 (Ф3): та же единственная точка записи признаков, что у модерации.
            await write_item_features(session, item, source=SOURCE_BACKFILL)
        summary.items_processed += 1
        if not attrs:
            summary.items_empty += 1
    return calls


# ── фаза 2: WardrobeItem OWN (полный детект) ─────────────────────────────────────────────────


@dataclass
class _Applied:
    empty: bool
    group: bool
    cat: bool
    warmth: bool


def _apply_detection(wi: WardrobeItem, payload: dict[str, Any]) -> _Applied:
    """Применить сырой detect-payload к OWN-вещи: ТОЛЬКО NULL-поля, существующие значения
    (юзерские или прежнего детекта) не перетираются никогда.

    - group_key вещи, если есть, — авторитет: детектная группа игнорируется, атомик принимается
      только при `ATOMIC_TO_GROUP[атомик] == group_key` (гейт FR-5.2, как в vision_detect —
      рассогласование роняет атомик, не группу). Легаси без группы получает детектную группу и
      атомик консистентной парой; атомик без группы не принимается (доктрина vision_detect:
      группа провалидирована отдельно и слабее ошибается).
    - warmth: детектное значение; если атомик известен, а про тепло модель смолчала — фолбэк
      `default_warmth(атомик)` (приоритет FR-1.3: живой vision сильнее дефолта).
    - visual_attrs: блок либо `{}`-маркер «спросили — промолчала» (гасит повторный вызов).
    """
    raw_group = payload.get("group_key")
    det_group = raw_group if isinstance(raw_group, str) and raw_group in _GROUP_KEYS else None
    raw_cat = payload.get("category_key")
    det_cat = raw_cat if isinstance(raw_cat, str) and raw_cat in ATOMIC_TO_GROUP else None
    raw_warmth = payload.get("warmth")
    det_warmth = (
        WardrobeWarmth(raw_warmth)
        if isinstance(raw_warmth, str) and raw_warmth in _WARMTH_KEYS
        else None
    )
    attrs = parse_visual_attrs(payload)

    group_filled = False
    if wi.group_key is None and det_group is not None:
        wi.group_key = det_group
        group_filled = True

    cat_filled = False
    if (
        wi.category_key is None
        and det_cat is not None
        and wi.group_key is not None
        and ATOMIC_TO_GROUP.get(det_cat) == wi.group_key
    ):
        wi.category_key = det_cat
        cat_filled = True

    warmth_filled = False
    if wi.warmth is None:
        new_warmth = det_warmth if det_warmth is not None else default_warmth(wi.category_key)
        if new_warmth is not None:
            wi.warmth = new_warmth
            warmth_filled = True

    wi.visual_attrs = attrs or dict(_EMPTY_MARKER)
    return _Applied(empty=not attrs, group=group_filled, cat=cat_filled, warmth=warmth_filled)


async def _own_pass(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    summary: BackfillSummary,
    *,
    limit: int,
    sleep_sec: float,
    call: NeuroCall,
) -> int:
    """Полный детект OWN-вещей: per-item коммит, бюджет вызовов общий с фазой 1."""
    if limit <= 0:
        return 0
    async with sm() as session:
        rows = (
            await session.execute(
                select(WardrobeItem.id, WardrobeItem.original_photo_key)
                .join(User, User.id == WardrobeItem.user_id)
                .where(*_own_filter())
                .order_by(WardrobeItem.id)
                .limit(limit)
            )
        ).all()

    calls = 0
    for wi_id, photo_key in rows:
        if photo_key.startswith(("http://", "https://")):
            # OWN-фото — всегда снапшот в приватном wardrobe/-ключе; URL тут может быть только
            # dev-классом. За чужим CDN не ходим — скип с логом, без пометки.
            summary.own_skipped_url += 1
            _log.info("backfill: wardrobe %s photo is a URL → skip", wi_id)
            continue
        raw = await _read_photo(storage, photo_key, f"wardrobe {wi_id}")
        if raw is None:
            summary.own_errors += 1
            continue

        if calls:
            await asyncio.sleep(sleep_sec)
        calls += 1
        payload = await call(settings, base64.b64encode(raw).decode(), _mime_for(photo_key))
        if payload is None:
            summary.own_errors += 1
            continue

        async with sm() as session, session.begin():
            wi = await session.get(WardrobeItem, wi_id)
            if wi is None or wi.visual_attrs is not None:
                continue  # гонка: вещь удалена / живое детект-эхо успело раньше — оно главнее
            applied = _apply_detection(wi, payload)
        summary.own_processed += 1
        summary.own_empty += int(applied.empty)
        summary.own_group_filled += int(applied.group)
        summary.own_cat_filled += int(applied.cat)
        summary.own_warmth_filled += int(applied.warmth)
    return calls


# ── фаза 3: SQL-снапшот FEED-копий ───────────────────────────────────────────────────────────


async def _feed_snapshot_pass(
    sm: async_sessionmaker[AsyncSession], summary: BackfillSummary
) -> None:
    """Снапшот блока в FEED-копии гардероба, где он NULL, — та же логика, что `add_feed_item`:
    через `parse_visual_attrs` (легаси-мусор из меты не протекает), пустой блок → NULL. Статус
    источника не фильтруем: копия живёт своей жизнью, а блок в мете уже добыт — новых денег
    этот проход не стоит. Бежит и при нуле обработанных: дочищает копии за прошлыми (в т.ч.
    упавшими) прогонами и за штатной модерацией."""
    async with sm() as session, session.begin():
        rows = (
            await session.execute(
                select(WardrobeItem, Item.moderation_meta)
                .join(Item, Item.id == WardrobeItem.item_id)
                .where(*_feed_snapshot_filter())
            )
        ).all()
        for wi, meta in rows:
            raw_attrs = (meta or {}).get("visual_attrs")
            snap = parse_visual_attrs(raw_attrs) if isinstance(raw_attrs, dict) else {}
            if snap:
                wi.visual_attrs = snap
                summary.feed_updated += 1


# ── фаза 4: SQL-дефолты утепления ────────────────────────────────────────────────────────────


async def _warmth_keys_pending(session: AsyncSession) -> list[tuple[str, int]]:
    """Пары (атомик, сколько строк без warmth) — только атомики, которым дефолт положен
    (`default_warmth` не None; сознательные None вроде ACC_BELTS не в счёте)."""
    rows = (
        await session.execute(
            select(WardrobeItem.category_key, func.count())
            .where(WardrobeItem.category_key.is_not(None), WardrobeItem.warmth.is_(None))
            .group_by(WardrobeItem.category_key)
        )
    ).all()
    return [(key, cnt) for key, cnt in rows if key is not None and default_warmth(key) is not None]


async def _warmth_defaults_pass(
    sm: async_sessionmaker[AsyncSession], summary: BackfillSummary
) -> None:
    """`warmth = default_warmth(category_key)` всем строкам «атомик есть, тепла нет», любым
    source_type. Python-функция — источник правды; NULL-only, юзерское/детектное тепло не
    перетирается. Идёт ПОСЛЕ фазы 2 — добирает и атомики, заполненные ею же (её собственный
    фолбэк покрывает лишь обработанные вещи, эта фаза — весь хвост)."""
    async with sm() as session, session.begin():
        for key, _cnt in await _warmth_keys_pending(session):
            w = default_warmth(key)
            if w is None:  # не бывает после фильтра выше, но mypy прав, что спрашивает
                continue
            res = await session.execute(
                update(WardrobeItem)
                .where(WardrobeItem.category_key == key, WardrobeItem.warmth.is_(None))
                .values(warmth=w)
            )
            summary.warmth_updated += cast("CursorResult[Any]", res).rowcount or 0


# ── фаза 5: синхронизация item_features ──────────────────────────────────────────────────────

_FEATURES_BATCH = 500


def _features_missing_filter() -> tuple[ColumnElement[bool], ...]:
    """Вещи, у которых есть что записать (непустой блок атрибутов, пол детской вещи или размер),
    а строки признаков нет. Строку пишет каждый вердикт, так что сюда попадают вещи, чей блок
    появился в обход модерации (ручная правка меты, прерванный прогон) — и всё, если миграцию
    катили на пустую таблицу. Непустой блок — не `{}`-маркер «спросили, промолчала»."""
    has_block = func.jsonb_typeof(Item.moderation_meta["visual_attrs"]) == "object"
    not_marker = Item.moderation_meta["visual_attrs"] != cast_sql(literal("{}"), JSONB)
    return (
        or_(
            has_block & not_marker,
            func.jsonb_typeof(Item.moderation_meta["kids_gender"]) == "string",
            Item.size.is_not(None),
        ),
        ~exists().where(ItemFeatures.item_id == Item.id),
    )


async def _features_sync_pass(
    sm: async_sessionmaker[AsyncSession], summary: BackfillSummary, *, resync: bool
) -> None:
    """Бесплатная фаза: признаки из уже лежащей меты тем же писателем, что у модерации.
    `resync=True` пересчитывает ВСЕ вещи (после смены словаря осей или порога уверенности).

    Пачками по `_FEATURES_BATCH` с `FOR UPDATE SKIP LOCKED`, каждая пачка своей транзакцией:
    вердикт модерации пишет мету и признаки под локом строки, и без лока здесь строка,
    прочитанная до вердикта, перезаписала бы свежие признаки старыми. Вещь под локом прямо
    сейчас модерируется — её признаки запишет сам вердикт, пропуск честный."""
    where = () if resync else _features_missing_filter()
    async with sm() as session:
        ids = list((await session.scalars(select(Item.id).where(*where).order_by(Item.id))).all())
    for start in range(0, len(ids), _FEATURES_BATCH):
        batch = ids[start : start + _FEATURES_BATCH]
        async with sm() as session, session.begin():
            items = (
                await session.scalars(
                    select(Item)
                    .where(Item.id.in_(batch))
                    .order_by(Item.id)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for item in items:
                if await write_item_features(session, item, source=SOURCE_BACKFILL) is not None:
                    summary.features_written += 1


async def _coverage(session: AsyncSession) -> tuple[int, int]:
    """Критерий приёмки Ф3: доля ACTIVE взрослой одежды с цветом, которому можно верить."""
    row = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(usable_color_clause()),
            )
            .select_from(Item)
            .join(Category, Category.id == Item.category_id)
            .outerjoin(ItemFeatures, ItemFeatures.item_id == Item.id)
            .where(
                Item.status == ItemStatus.ACTIVE,
                Category.group_key.in_(ADULT_APPAREL_GROUPS),
            )
        )
    ).one()
    return int(row[0]), int(row[1])


# ── оркестратор ──────────────────────────────────────────────────────────────────────────────


async def run_backfill(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    *,
    limit: int = 200,
    estimate: bool = False,
    sleep_sec: float = 0.5,
    attrs_call: NeuroCall = call_attrs_anthropic,
    detect_call: NeuroCall = call_detect_anthropic,
    resync_features: bool = False,
) -> BackfillSummary:
    """Весь бэкфилл, фазы строго по порядку. `estimate=True` — только посчитать объём и цену по
    каждой фазе: ни вызовов провайдера, ни чтений S3, ни единой записи в БД."""
    summary = BackfillSummary()
    async with sm() as session:
        summary.items_candidates = (
            await session.scalar(select(func.count()).select_from(Item).where(*_item_filter()))
        ) or 0
        summary.own_candidates = (
            await session.scalar(
                select(func.count())
                .select_from(WardrobeItem)
                .join(User, User.id == WardrobeItem.user_id)
                .where(*_own_filter())
            )
        ) or 0
        summary.own_no_consent = (
            await session.scalar(
                select(func.count())
                .select_from(WardrobeItem)
                .join(User, User.id == WardrobeItem.user_id)
                .where(*_own_filter(consent=False))
            )
        ) or 0
        summary.feed_pending = (
            await session.scalar(
                select(func.count())
                .select_from(WardrobeItem)
                .join(Item, Item.id == WardrobeItem.item_id)
                .where(*_feed_snapshot_filter())
            )
        ) or 0
        summary.warmth_pending = sum(cnt for _k, cnt in await _warmth_keys_pending(session))
        summary.features_pending = (
            await session.scalar(
                select(func.count()).select_from(Item).where(*_features_missing_filter())
            )
        ) or 0

    if estimate:
        async with sm() as session:
            summary.coverage_total, summary.coverage_with_color = await _coverage(session)
        summary.est_cost_usd = (
            summary.items_candidates * _est_attrs_usd() + summary.own_candidates * _est_detect_usd()
        )
        return summary

    calls_1 = await _items_pass(
        sm, storage, settings, summary, limit=limit, sleep_sec=sleep_sec, call=attrs_call
    )
    calls_2 = await _own_pass(
        sm,
        storage,
        settings,
        summary,
        limit=limit - calls_1,
        sleep_sec=sleep_sec,
        call=detect_call,
    )
    await _feed_snapshot_pass(sm, summary)
    await _warmth_defaults_pass(sm, summary)
    await _features_sync_pass(sm, summary, resync=resync_features)
    async with sm() as session:
        summary.coverage_total, summary.coverage_with_color = await _coverage(session)
    summary.est_cost_usd = calls_1 * _est_attrs_usd() + calls_2 * _est_detect_usd()
    return summary


def _coverage_line(summary: BackfillSummary) -> str:
    total, with_color = summary.coverage_total, summary.coverage_with_color
    share = with_color / total if total else 1.0
    flag = "" if share >= 0.95 else " — НИЖЕ 95% (приёмка Ф3)"
    return f"Покрытие: ACTIVE взрослая одежда с цветом {with_color}/{total} ({share:.1%}){flag}"


def _print_summary(summary: BackfillSummary, *, estimate: bool) -> None:
    if estimate:
        neuro_calls = summary.items_candidates + summary.own_candidates
        print(
            f"Фаза 1 — лента, Item без visual_attrs: {summary.items_candidates} вещ. "
            f"· ≈ ${summary.items_candidates * _est_attrs_usd():.2f}\n"
            f"Фаза 2 — гардероб OWN без нейро-блока: {summary.own_candidates} вещ. "
            f"· ≈ ${summary.own_candidates * _est_detect_usd():.2f} "
            f"(ещё {summary.own_no_consent} без согласия Цели 4 — скип)\n"
            f"Фаза 3 — FEED-копии, ждущие снапшота: {summary.feed_pending} (SQL, бесплатно)\n"
            f"Фаза 4 — утепление по дефолту атомика: {summary.warmth_pending} (SQL, бесплатно)\n"
            f"Фаза 5 — вещи без строки item_features: {summary.features_pending} (бесплатно)\n"
            f"{_coverage_line(summary)}\n"
            f"Итого нейро-вызовов: {neuro_calls} · ≈ ${summary.est_cost_usd:.2f}"
        )
        return
    print(
        "Готово.\n"
        f"Фаза 1 — лента: кандидатов {summary.items_candidates}, "
        f"обработано {summary.items_processed} (пустой маркер: {summary.items_empty}), "
        f"URL-скипов {summary.items_skipped_url}, ошибок {summary.items_errors}\n"
        f"Фаза 2 — гардероб OWN: кандидатов {summary.own_candidates} "
        f"(без Цели 4: {summary.own_no_consent} — скип), "
        f"обработано {summary.own_processed} (пустой маркер: {summary.own_empty}),\n"
        f"          заполнено: группа {summary.own_group_filled}, "
        f"атомик {summary.own_cat_filled}, утепление {summary.own_warmth_filled}; "
        f"URL-скипов {summary.own_skipped_url}, ошибок {summary.own_errors}\n"
        f"Фаза 3 — FEED-снапшоты: заполнено {summary.feed_updated} (ждало {summary.feed_pending})\n"
        f"Фаза 4 — дефолты утепления: заполнено {summary.warmth_updated} "
        f"(ждало {summary.warmth_pending})\n"
        f"Фаза 5 — item_features: записано {summary.features_written} "
        f"(без строки было {summary.features_pending})\n"
        f"{_coverage_line(summary)}\n"
        f"Примерная стоимость прогона ≈ ${summary.est_cost_usd:.2f} "
        f"(ошибки и хвост добьёт повторный запуск — оплаченное не повторяется)"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Полный бэкфилл нейро-данных: лента + гардероб (§12.2, B-77, D-118)"
    )
    parser.add_argument(
        "--limit", type=int, default=200, help="максимум нейро-вызовов за прогон (фазы 1+2)"
    )
    parser.add_argument(
        "--estimate", action="store_true", help="только посчитать объём и цену по фазам"
    )
    parser.add_argument("--sleep", type=float, default=0.5, help="пауза между вызовами, сек")
    parser.add_argument(
        "--model",
        choices=sorted(_MODEL_IDS),
        default="sonnet",
        help="нейро-модель обеих фаз (дефолт sonnet — качество важнее цены для разового прогона)",
    )
    parser.add_argument(
        "--resync-features",
        action="store_true",
        help="пересчитать item_features у ВСЕХ вещей (после смены словаря осей или порога)",
    )
    args = parser.parse_args()
    global _active_model  # noqa: PLW0603 — CLI-параметр процесса, читается двумя фазами
    _active_model = args.model

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    if not args.estimate and (settings.neuro_provider != "anthropic" or not settings.neuro_api_key):
        raise SystemExit(
            "Боевой прогон требует NEURO_PROVIDER=anthropic и живой NEURO_API_KEY "
            "(--estimate работает без них)."
        )
    # Импорт здесь, а не в шапке: модульный импорт app.core.db создаёт engine из env — тестам,
    # которые дают свой sessionmaker, этот сайд-эффект не нужен.
    from app.core.db import SessionFactory

    storage = make_storage(settings)
    summary = asyncio.run(
        run_backfill(
            SessionFactory,
            storage,
            settings,
            limit=args.limit,
            estimate=args.estimate,
            sleep_sec=args.sleep,
            resync_features=args.resync_features,
        )
    )
    _print_summary(summary, estimate=args.estimate)


if __name__ == "__main__":
    main()
