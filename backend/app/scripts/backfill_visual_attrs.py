"""Разовый бэкфилл визуальных атрибутов (§12.2 feed-signals.md) для живого стока.

НОВЫЕ вещи получают блок из девяти осей (`moderation._ATTR_FIELDS`) прямо при модерации;
существующий сток, промодерированный ДО §12.2, остаётся без атрибутов — и атрибутный вкус в
ленте (§13) по нему слеп. Этот скрипт закрывает дыру одним проходом:

1. Нейро-проход: вещи в живых статусах (ACTIVE / PENDING_ACCEPTANCE / RESERVED — то, что ещё
   увидят люди) без `visual_attrs` в `moderation_meta` → один attrs-only вызов Haiku по ОДНОМУ
   лучшему кадру → блок пишется в `moderation_meta['visual_attrs']`.
2. SQL-проход: свежие блоки снапшотятся в `wardrobe_items.visual_attrs` для FEED-копий, где там
   NULL — тем же движением, что `add_feed_item` (через `parse_visual_attrs`, пустой блок → NULL).
   OWN-вещи гардероба НЕ трогаются (D-126: их фото нейронке ретроактивно не отдаём).

Запуск — руками из терминала backend-контейнера (Coolify), env тот же, что у бэкенда:

    python -m app.scripts.backfill_visual_attrs --estimate   # посчитать объём и цену, без вызовов
    python -m app.scripts.backfill_visual_attrs --limit 200  # боевой прогон

Трансграничка (152-ФЗ): новых правовых поверхностей НЕТ. Фото каждой из этих вещей УЖЕ уходило
тому же зарубежному провайдеру при модерации (D-05) — скрипт повторяет ровно ту передачу ради
описательных осей. Это принципиально отличает его от батча по OWN-гардеробу, запрещённого D-126
п.3: там фото провайдеру никогда не отправлялись.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.egress import foreign_client
from app.models.enums import ItemStatus, WardrobeSourceType
from app.models.item import Item
from app.models.wardrobe_item import WardrobeItem
from app.services.moderation import (
    _ATTR_PROMPT,
    _TEXT_MODEL,
    _extract_tool_input,
    anthropic_base,
    attr_props_anthropic,
    parse_visual_attrs,
)
from app.services.storage import StorageProvider, make_storage

_log = logging.getLogger("swap.backfill_visual_attrs")

# Сток, который ещё увидят люди: лента (ACTIVE), решает отдающий (PENDING_ACCEPTANCE), ждёт
# передачи (RESERVED). Терминальные и модерационные статусы не бэкфиллим — деньги за атрибуты,
# которые никто не прочитает.
_LIVE_STATUSES: tuple[ItemStatus, ...] = (
    ItemStatus.ACTIVE,
    ItemStatus.PENDING_ACCEPTANCE,
    ItemStatus.RESERVED,
)

# МАРКЕР «прошли без атрибутов» — пустой dict под ключом `visual_attrs`. Форма выбрана не
# случайно: штатный писатель (`moderation_service._audit_meta`) пишет ключ ТОЛЬКО при непустом
# блоке, поэтому голый `{}` там может появиться только из этого скрипта и читается однозначно —
# «спросили, модель промолчала». Скип-предикат смотрит на НАЛИЧИЕ ключа, а не на содержимое, так
# что маркер гасит повторный платный вызов; а `parse_visual_attrs({})` → `{}` → SQL-проход
# оставляет wardrobe-копии NULL — ровно как `add_feed_item` (`snap_attrs or None`).
_EMPTY_MARKER: dict[str, Any] = {}

# §12.2: ОДИН источник осей на все вызовы — тул выводится из `attr_props_anthropic()`, как в
# vision_detect, а не переписывается здесь руками.
_ATTR_PROPS: dict[str, dict[str, Any]] = attr_props_anthropic()

_BACKFILL_TOOL: dict[str, Any] = {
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

# Минимальный промпт: только атрибуты, никакой модерации/категорий — вердикт по этим вещам давно
# вынесен. Довесок `_ATTR_PROMPT` общий с обоими штатными вызовами (одна система координат,
# та же доктрина «пусто дешевле ошибки»).
_PROMPT = (
    "На фото — б/у вещь (одежда, обувь или аксессуар), которую отдают в приложении. Категорию, "
    "состояние и допустимость оценивать НЕ нужно — только опиши внешний вид главной вещи.\n"
    + _ATTR_PROMPT
    + "Отвечай только через инструмент."
)

# Оценка цены одного вызова (Haiku 4.5: $1/M input, $5/M output). Вход ≈ одно фото ≤1200px
# (~1.5–2.5k токенов, у Anthropic ≈ w·h/750) + промпт со схемой тула (~0.8k); выход ≤ ~150
# токенов. Итого ~$0.003; берём с запасом.
_EST_COST_USD_PER_ITEM = 0.004


@dataclass
class BackfillSummary:
    candidates: int = 0  # сколько вещей подпадает под бэкфилл всего (без учёта --limit)
    processed: int = 0  # блок записан (включая пустой маркер)
    empty: int = 0  # из processed: модель промолчала → маркер `{}`
    skipped_url: int = 0  # dev-сид держит Unsplash-URL вместо S3-ключа — известный класс, скип
    errors: int = 0  # транзиентные падения (storage/сеть/флейк) — добьёт следующий прогон
    wardrobe_pending: int = 0  # FEED-копий с NULL, ждущих снапшота (на момент старта)
    wardrobe_updated: int = 0
    est_cost_usd: float = 0.0


def _candidate_filter() -> tuple[ColumnElement[bool], ...]:
    """Живой сток без блока атрибутов. `meta -> 'visual_attrs' IS NULL` покрывает разом и
    NULL-мету, и отсутствие ключа; маркер `{}` даёт non-NULL → скип в любом виде."""
    return (
        Item.status.in_(_LIVE_STATUSES),
        Item.moderation_meta["visual_attrs"].is_(None),
    )


async def call_attrs_anthropic(
    settings: Settings, image_b64: str, mime: str
) -> dict[str, Any] | None:
    """Один attrs-only вызов Haiku (та же модель/плумбинг, что vision_detect: `_TEXT_MODEL`,
    `foreign_client`, форс-тул). Возвращает провалидированный `parse_visual_attrs`-блок (может
    быть пустым `{}` — ставим маркер) либо None при транзиентной ошибке (вещь НЕ помечается,
    добьёт следующий прогон)."""
    body = {
        "model": _TEXT_MODEL,
        # Прецедент vision_detect (§12.2): обрезанный по лимиту tool_use не парсится ВООБЩЕ,
        # экономия десятка токенов здесь теряет весь вызов.
        "max_tokens": 400,
        "tools": [_BACKFILL_TOOL],
        "tool_choice": {"type": "tool", "name": _BACKFILL_TOOL["name"]},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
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
        async with foreign_client(settings.neuro_timeout_sec) as client:
            resp = await client.post(f"{endpoint}/v1/messages", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:  # ValueError покрывает JSONDecodeError
        _log.warning("attrs call failed: %s", exc)
        return None
    if data.get("stop_reason") == "refusal":
        # Отказ модели детерминирован (см. AnthropicModerationProvider) — повтор жжёт деньги на
        # тот же ответ. Помечаем вещь пройденной без атрибутов.
        return {}
    payload = _extract_tool_input(data)
    if payload is None:
        return None  # флейк форс-тула — стоит повторить следующим прогоном
    return parse_visual_attrs(payload)


AttrsCall = Callable[[Settings, str, str], Awaitable[dict[str, Any] | None]]


def _pick_photo(photos: list[str], meta: dict[str, Any] | None) -> str:
    """Лучший кадр: `best_tryon_photo_index` из вердикта модерации (вещь видна целиком), иначе
    кадр 0 — обложка, её видят в ленте."""
    idx = (meta or {}).get("best_tryon_photo_index")
    if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(photos):
        return photos[idx]
    return photos[0]


async def _read_photo(storage: StorageProvider, key: str, item_id: int) -> bytes | None:
    """Байты кадра из S3 — тем же путём, что `moderation._read_images`, включая один ретрай:
    блип чтения — самый дешёвый транзиент (ноль LLM-токенов)."""
    for attempt in (1, 2):
        try:
            return await storage.get(key)
        except Exception:  # noqa: BLE001 — битый/вычищенный ключ или блип S3: ретрай, потом скип
            if attempt == 1:
                await asyncio.sleep(0.3)
    _log.warning("backfill: could not read photo %s for item %s", key, item_id)
    return None


async def _neuro_pass(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    summary: BackfillSummary,
    *,
    limit: int,
    sleep_sec: float,
    call: AttrsCall,
) -> None:
    """Проход 1: по одному вызову на вещь-кандидата, каждая вещь коммитится отдельно — упавший
    посреди прогона скрипт не теряет оплаченные ответы, а рестарт продолжает с недоделанных."""
    async with sm() as session:
        rows = (
            await session.execute(
                select(Item.id, Item.photos, Item.moderation_meta)
                .where(*_candidate_filter())
                .order_by(Item.id)
                .limit(limit)
            )
        ).all()

    first = True
    for item_id, photos, meta in rows:
        if not first:
            # Троттлинг МЕЖДУ вызовами: не долбим провайдера и держимся ниже rate-limit'ов.
            await asyncio.sleep(sleep_sec)
        first = False

        if not photos:
            summary.errors += 1
            _log.warning("backfill: item %s has no photos", item_id)
            continue
        key = _pick_photo(list(photos), meta)
        if key.startswith(("http://", "https://")):
            # Известный класс: dev-сид держит Unsplash-URL вместо S3-ключа. За чужим CDN не
            # ходим — скип с логом; прод сюда не попадает (там фото всегда ключи).
            summary.skipped_url += 1
            _log.info("backfill: item %s photo is a URL (dev seed) → skip", item_id)
            continue
        raw = await _read_photo(storage, key, item_id)
        if raw is None:
            summary.errors += 1
            continue
        mime = "image/png" if key.lower().endswith(".png") else "image/jpeg"

        # Вызов — ВНЕ БД-транзакции: держать транзакцию открытой на секунды сетевого вызова
        # незачем, а упавший вызов не должен ничего откатывать.
        attrs = await call(settings, base64.b64encode(raw).decode(), mime)
        if attrs is None:
            summary.errors += 1
            continue

        async with sm() as session, session.begin():
            item = await session.get(Item, item_id)
            if item is None:
                continue
            live_meta = item.moderation_meta or {}
            if "visual_attrs" in live_meta:
                continue  # гонка с ремодерацией/повторным прогоном — их блок главнее
            # Новый dict, не мутация на месте: JSONB-колонка без MutableDict не видит in-place
            # правок, и апдейт молча бы не уехал.
            item.moderation_meta = {**live_meta, "visual_attrs": attrs or _EMPTY_MARKER}
        summary.processed += 1
        if not attrs:
            summary.empty += 1


async def _wardrobe_pass(sm: async_sessionmaker[AsyncSession], summary: BackfillSummary) -> None:
    """Проход 2 (SQL, без вызовов): снапшот блока в FEED-копии гардероба, где он NULL, — та же
    логика, что `add_feed_item`: через `parse_visual_attrs` (легаси-мусор из меты не протекает),
    пустой блок → NULL. Статус источника не фильтруем: копия живёт своей жизнью, а блок в мете
    уже добыт — новых денег этот проход не стоит. OWN-вещи не трогаем (D-126)."""
    async with sm() as session, session.begin():
        rows = (
            await session.execute(
                select(WardrobeItem, Item.moderation_meta)
                .join(Item, Item.id == WardrobeItem.item_id)
                .where(
                    WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
                    WardrobeItem.visual_attrs.is_(None),
                    Item.moderation_meta["visual_attrs"].is_not(None),
                )
            )
        ).all()
        for wi, meta in rows:
            raw_attrs = (meta or {}).get("visual_attrs")
            snap = parse_visual_attrs(raw_attrs) if isinstance(raw_attrs, dict) else {}
            if snap:
                wi.visual_attrs = snap
                summary.wardrobe_updated += 1


async def run_backfill(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    *,
    limit: int = 200,
    estimate: bool = False,
    sleep_sec: float = 0.5,
    call: AttrsCall = call_attrs_anthropic,
) -> BackfillSummary:
    """Весь бэкфилл. `estimate=True` — только посчитать объём и цену: ни вызовов провайдера,
    ни чтений S3, ни единой записи в БД."""
    summary = BackfillSummary()
    async with sm() as session:
        summary.candidates = (
            await session.scalar(select(func.count()).select_from(Item).where(*_candidate_filter()))
        ) or 0
        summary.wardrobe_pending = (
            await session.scalar(
                select(func.count())
                .select_from(WardrobeItem)
                .join(Item, Item.id == WardrobeItem.item_id)
                .where(
                    WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
                    WardrobeItem.visual_attrs.is_(None),
                    Item.moderation_meta["visual_attrs"].is_not(None),
                )
            )
        ) or 0

    if estimate:
        summary.est_cost_usd = summary.candidates * _EST_COST_USD_PER_ITEM
        return summary

    await _neuro_pass(
        sm, storage, settings, summary, limit=limit, sleep_sec=sleep_sec, call=call
    )
    # SQL-проход бежит и при нуле обработанных: он дочищает копии за прошлыми (в т.ч. упавшими)
    # прогонами и за штатной модерацией, чей блок появился после добавления копии в шкаф.
    await _wardrobe_pass(sm, summary)
    summary.est_cost_usd = (summary.processed + summary.errors) * _EST_COST_USD_PER_ITEM
    return summary


def _print_summary(summary: BackfillSummary, *, estimate: bool) -> None:
    if estimate:
        print(
            f"Кандидатов на бэкфилл: {summary.candidates} вещ. · "
            f"примерная цена ≈ ${summary.est_cost_usd:.2f} "
            f"(~{_EST_COST_USD_PER_ITEM * 1000:.0f}$ за 1000 вещей)\n"
            f"Wardrobe FEED-копий, ждущих снапшота из меты: {summary.wardrobe_pending}"
        )
        return
    print(
        f"Готово. Кандидатов было: {summary.candidates}\n"
        f"  обработано: {summary.processed} (из них пустой блок-маркер: {summary.empty})\n"
        f"  пропущено (URL-фото из dev-сида): {summary.skipped_url}\n"
        f"  ошибок (добьёт следующий прогон): {summary.errors}\n"
        f"  wardrobe-копий заполнено: {summary.wardrobe_updated}\n"
        f"  примерная стоимость прогона ≈ ${summary.est_cost_usd:.2f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Бэкфилл visual_attrs живого стока (§12.2)")
    parser.add_argument("--limit", type=int, default=200, help="максимум вызовов за прогон")
    parser.add_argument(
        "--estimate", action="store_true", help="только посчитать объём и цену, без вызовов"
    )
    parser.add_argument("--sleep", type=float, default=0.5, help="пауза между вызовами, сек")
    args = parser.parse_args()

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
        )
    )
    _print_summary(summary, estimate=args.estimate)


if __name__ == "__main__":
    main()
