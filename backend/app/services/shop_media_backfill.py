"""Прогон «обработать все фото магазина» (D-0.48, владелец 23.09).

Зачем. При снятии фида обрабатываются только первые `FEED_PREFETCH_FRAMES` кадра карточки, а
остальные доезжают лениво — когда человек долистал галерею до второго фото. Для ленты этого
хватает, для ВЫПУСКА магазина нет: владелец хочет увидеть, что каталог готов целиком, и только
потом поставить галку `ready_for_feed`. Отсюда ручной прогон из CRM.

Как он устроен и почему именно так.

**Пейсинг по глубине очереди, а не по расписанию.** Очередь `arq:queue:media` одна на всё:
вырезки гардероба, примерки, кадры магазинов. 23.09 первый же прогон Спортмастера положил в неё
6 372 задания одним махом, и пользовательские вырезки встали бы за ними в хвост на часы (вычищать
пришлось руками через Valkey). Поэтому тик СНАЧАЛА смотрит, сколько заданий уже ждёт, и
докладывает порцию, только если очередь ниже `shop_media_backfill_queue_target`. Получается
自-регулируемый конвейер: медиа-воркер разгребает — мы подкладываем, воркер занят — мы молчим.

**Курсор по id, а не «пока есть сырые кадры».** Кадр, который не скачался (мёртвая ссылка на CDN
магазина, битый файл), остаётся сырым навсегда, и выборка «у кого есть сырые» отдавала бы его на
каждом тике — прогон не кончился бы никогда. Тик идёт строго вперёд по `id`; дошли до конца —
прогон `done`. Повторный запуск начинает с нуля и даёт неудачникам ещё один шанс: это и есть
«попробовать ещё раз», только руками и осознанно.

**Прогресс не хранится.** `done/total` считает SQL по самим `pictures` (`progress`): обработанный
элемент — словарь с `preview_key`, необработанный — голая строка. Счётчик в колонке разошёлся бы
с реальностью на первой же ошибке, а кадры — не разойдутся.

**Выключенный магазин прогон не гоняет.** Если магазин погасили (CRM или env) на середине —
следующий тик ставит прогон на паузу, а не жжёт очередь на невидимый каталог.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.enums import ShopProductStatus
from app.models.shop import ShopProduct, ShopStore

_log = logging.getLogger("swap.shop.backfill")

EnqueueMedia = Callable[[int, int | None], Awaitable[None]]
QueueDepth = Callable[[], Awaitable[int]]

#: Статусы карточек, чьи кадры имеет смысл готовить. `HIDDEN` не берём: они либо исключены
#: навсегда (D-0.35), либо погашены вместе с магазином. `UNMAPPED` берём — узел может получить
#: решение модератора и уехать в `ACTIVE` уже после прогона, и ждать кадры второй раз незачем.
TARGET_STATUSES = (
    ShopProductStatus.ACTIVE,
    ShopProductStatus.UNMAPPED,
    ShopProductStatus.SOLD_OUT,
)

RUNNING = "running"
PAUSED = "paused"
DONE = "done"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def state_of(store: ShopStore) -> dict[str, Any]:
    """Состояние прогона; пустой словарь — не запускали ни разу."""
    raw = store.media_backfill
    return dict(raw) if isinstance(raw, dict) else {}


def is_running(store: ShopStore) -> bool:
    return state_of(store).get("status") == RUNNING


def start(store: ShopStore, *, moderator_id: int | None) -> dict[str, Any]:
    """Новый прогон с начала каталога. Повторный запуск поверх идущего — не создаёт второго
    (вызывающий проверяет `is_running` и отвечает 409), а поверх завершённого начинает заново:
    у кадров, которые не скачались в прошлый раз, появляется ещё попытка."""
    state = {
        "status": RUNNING,
        "started_at": _now(),
        "updated_at": _now(),
        "by": moderator_id,
        "cursor": 0,
        "queued": 0,
        "run": state_of(store).get("run", 0) + 1,
    }
    store.media_backfill = state
    return state


def stop(store: ShopStore, *, reason: str) -> dict[str, Any]:
    """Пауза. Задания, уже лежащие в очереди, доработают — обрывать скачивание на полпути
    бессмысленно; мы перестаём подкладывать новые. Курсор остаётся, «Продолжить» идёт с него."""
    state = state_of(store)
    state.update({"status": PAUSED, "updated_at": _now(), "stopped_reason": reason})
    store.media_backfill = state
    return state


def resume(store: ShopStore) -> dict[str, Any]:
    state = state_of(store)
    state.update({"status": RUNNING, "updated_at": _now()})
    state.pop("stopped_reason", None)
    store.media_backfill = state
    return state


#: SQL-правило «кадр обработан» = `shop_media.is_processed`: словарь с непустым `preview_key`.
#: Всё остальное — голая строка или запись со счётчиком неудач (`shop_sync_service.media_fails`) —
#: необработанное.
PROCESSED_SQL = "(jsonb_typeof(e) = 'object' AND COALESCE(e->>'preview_key', '') <> '')"


def _raw_frames_exists() -> Any:
    """У карточки есть НЕобработанный кадр. Мёртвые кадры (не скачались `MEDIA_DEAD_AFTER` раз)
    сюда ВХОДЯТ намеренно: снятие фида их уже не гоняет, и запуск прогона из CRM — единственное
    «попробуй ещё раз» для них."""
    return text(
        "EXISTS (SELECT 1 FROM jsonb_array_elements(shop_products.pictures) e"  # noqa: S608 — предикат из константы модуля, не из данных
        f" WHERE NOT {PROCESSED_SQL})"
    )


def _todo_query(store_id: int, cursor: int, limit: int) -> Select[tuple[int]]:
    return (
        select(ShopProduct.id)
        .where(
            ShopProduct.store_id == store_id,
            ShopProduct.id > cursor,
            ShopProduct.status.in_(TARGET_STATUSES),
            _raw_frames_exists(),
        )
        .order_by(ShopProduct.id)
        .limit(limit)
    )


async def progress(session: AsyncSession, store_id: int) -> tuple[int, int]:
    """(обработано, всего) КАДРОВ магазина по целевым статусам. Единица — кадр, а не карточка:
    карточка с одним готовым фото из шести не готова ни для галереи, ни для примерки."""
    row = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM((SELECT count(*) FROM jsonb_array_elements(p.pictures) e"  # noqa: S608 — предикат из константы модуля
                f"   WHERE {PROCESSED_SQL})), 0) AS done,"
                "  COALESCE(SUM(jsonb_array_length(p.pictures)), 0) AS total"
                " FROM shop_products p"
                " WHERE p.store_id = :sid AND p.status = ANY(:statuses)"
            ).bindparams(sid=store_id, statuses=[s.value for s in TARGET_STATUSES])
        )
    ).one()
    return int(row.done or 0), int(row.total or 0)


async def tick_store(
    session: AsyncSession,
    settings: Settings,
    store: ShopStore,
    *,
    enqueue: EnqueueMedia,
    queue_depth: QueueDepth,
    store_is_live: Callable[[ShopStore], bool],
) -> dict[str, Any]:
    """Один шаг прогона одного магазина. Возвращает, что сделали, — для лога и тестов."""
    state = state_of(store)
    if state.get("status") != RUNNING:
        return {"skipped": "not_running"}
    if not store_is_live(store):
        stop(store, reason="store_disabled")
        _log.info("shop backfill: %s paused, store is off", store.connector_key)
        return {"paused": "store_disabled"}
    depth = await queue_depth()
    if depth >= settings.shop_media_backfill_queue_target:
        # Медиа-воркер ещё не разгрёб прошлую порцию: ничего не кладём, ждём следующий тик.
        return {"skipped": "queue_busy", "depth": depth}
    room = min(
        settings.shop_media_backfill_batch,
        max(settings.shop_media_backfill_queue_target - depth, 0),
    )
    if room <= 0:
        return {"skipped": "queue_busy", "depth": depth}
    cursor = int(state.get("cursor") or 0)
    ids = list(await session.scalars(_todo_query(store.id, cursor, room)))
    if not ids:
        state.update({"status": DONE, "updated_at": _now(), "finished_at": _now()})
        store.media_backfill = state
        _log.info("shop backfill: %s done, queued=%s", store.connector_key, state.get("queued"))
        return {"done": True}
    for product_id in ids:
        await enqueue(product_id, None)  # None = все кадры карточки, не только первые три
    state.update(
        {
            "status": RUNNING,
            "cursor": ids[-1],
            "queued": int(state.get("queued") or 0) + len(ids),
            "updated_at": _now(),
        }
    )
    store.media_backfill = state
    _log.info(
        "shop backfill: %s queued=%d cursor=%d depth=%d",
        store.connector_key,
        len(ids),
        ids[-1],
        depth,
    )
    return {"queued": len(ids), "cursor": ids[-1]}


async def tick(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    enqueue: EnqueueMedia,
    queue_depth: QueueDepth,
    store_is_live: Callable[[ShopStore], bool],
) -> dict[str, Any]:
    """Крон: шаг по каждому магазину с идущим прогоном. Магазины берём по одному в своей
    транзакции — падение на одном не должно отменять работу по остальным."""
    async with sm() as session:
        keys = list(
            await session.scalars(
                select(ShopStore.connector_key).where(
                    ShopStore.media_backfill["status"].astext == RUNNING
                )
            )
        )
    out: dict[str, Any] = {"stores": len(keys), "queued": 0, "done": 0}
    for key in keys:
        async with sm() as session:
            store = await session.scalar(
                select(ShopStore).where(ShopStore.connector_key == key).with_for_update()
            )
            if store is None:  # pragma: no cover — строку удалили между выборками
                continue
            result = await tick_store(
                session,
                settings,
                store,
                enqueue=enqueue,
                queue_depth=queue_depth,
                store_is_live=store_is_live,
            )
            await session.commit()
        out["queued"] += int(result.get("queued") or 0)
        out["done"] += 1 if result.get("done") else 0
    return out


async def queued_products(session: AsyncSession, store_id: int) -> int:
    """Сколько карточек магазина ещё ждут обработки кадров (для подписи в CRM)."""
    return int(
        await session.scalar(
            select(func.count())
            .select_from(ShopProduct)
            .where(
                ShopProduct.store_id == store_id,
                ShopProduct.status.in_(TARGET_STATUSES),
                _raw_frames_exists(),
            )
        )
        or 0
    )
