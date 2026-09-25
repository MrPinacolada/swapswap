"""Раздел «Магазины» в CRM (D-0.36, 08-ui-final §1.5 строка `admin` и §3).

Три поверхности: список магазинов по реестру коннекторов, рубильник/города/размещение магазина
и очередь несматченных узлов `shop_category_map` с решением модератора (19-feed-mapping §3.5).

Что здесь принципиально:

- Список строится по `CONNECTORS`, а не по `shop_stores`: коннектор без строки (ещё не снимался)
  виден с `enabled = null`. Строки без коннектора (магазин сняли из кода, каталог остался) тоже
  показываются — их ещё можно выключить, чтобы каталог погас.
- Env-выключатель (`SHOP_DISABLED_CONNECTORS`, D-0.34) сильнее CRM: включить такой магазин или
  запустить его снятие из CRM нельзя (409), а не «включили, и ничего не произошло».
- Смена флага и решение по узлу применяются к карточкам СРАЗУ, одним UPDATE, чтобы модератор
  увидел эффект без ожидания ночного снятия. Источник правды всё равно снятие
  (`shop_sync_service.apply_products`): оно пройдёт по тем же карточкам заново и исправит то,
  чего мгновенный UPDATE знать не может (исключения коннектора по названию — у карточки нет
  отметки «исключена», она либо не создаётся, либо гаснет при снятии).
- Аудит (D-113) — в ту же транзакцию, что и действие (`audit_service.record`), без ПД в `reason`.

Транзакцией владеет этот модуль (как `money_tables`): роутер тонкий, тесты идут через API.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy import case, func, literal, select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import (
    AdminAuditAction,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.shop import ShopCategoryMap, ShopProduct, ShopStore
from app.schemas.admin_shop import (
    AdminShopCategoryMapDecideOut,
    AdminShopCategoryMapOut,
    AdminShopCategoryMapRow,
    AdminShopFramesOut,
    AdminShopProductCounts,
    AdminShopStorePatch,
    AdminShopStoreRow,
)
from app.schemas.category import CategoryGroupRead, CategoryRead
from app.services import audit_service, money_tables, shop_frames
from app.services import shop_media_backfill as backfill
from app.services.category_service import CATEGORY_GROUPS
from app.services.geo import SUPPORTED_CITIES
from app.services.shop_sync_service import (
    MEDIA_DEAD_AFTER,
    SOLD_OUT_AFTER_MISSES,
    connector_env_disabled,
    hide_store_products,
    sync_lock_key,
)
from app.services.storage import StorageProvider
from app.shop.registry import CONNECTORS

_log = logging.getLogger("swap.shop.admin")

# Примеров названий на узел в очереди (ТЗ раздела: «до 5»).
EXAMPLES_PER_NODE = 5
MAP_PAGE_MAX = 100

SyncEnqueuer = Callable[[str], Awaitable[bool]]


# ── Реестр ↔ база ─────────────────────────────────────────────────────────────────────────────


def _network_of(connector: Any) -> ShopNetwork:
    """Коннектор держит сеть строкой (`"admitad"`, `app/shop/dto.py::NetworkKey`), база —
    enum'ом (`ADMITAD`). Принимаем оба вида, чтобы список не падал на любом из них."""
    raw = getattr(connector, "network", "")
    if isinstance(raw, ShopNetwork):
        return raw
    return ShopNetwork(str(raw).strip().upper())


def _placement_of(connector: Any) -> ShopPlacement:
    raw = getattr(connector, "placement", "main")
    if isinstance(raw, ShopPlacement):
        return raw
    return ShopPlacement(str(raw).strip().upper())


def _connector_key(raw: str) -> str:
    return raw.strip().lower()


def _st(value: ShopProductStatus) -> Any:
    """Литерал статуса с типом колонки: в `CASE` без явного типа asyncpg шлёт text, и Postgres
    отказывается класть его в enum-колонку."""
    return literal(value, type_=ShopProduct.status.type)


def _store_is_live(settings: Settings, store: ShopStore) -> bool:
    """Карточки магазина могут быть ACTIVE: включён в CRM и не выключен окружением."""
    return bool(store.enabled) and not connector_env_disabled(settings, store.connector_key)


# ── Список магазинов ──────────────────────────────────────────────────────────────────────────


async def list_stores(
    session: AsyncSession, settings: Settings, storage: StorageProvider | None = None
) -> list[AdminShopStoreRow]:
    stores = {s.connector_key: s for s in (await session.scalars(select(ShopStore))).all()}
    counts = await _product_counts(session)
    pending = await _pending_nodes(session)
    frames = await _frame_counts(session)
    media = await _media_counts(session)

    rows: list[AdminShopStoreRow] = []
    for key, connector in CONNECTORS.items():
        store = stores.pop(key, None)
        rows.append(
            _store_row(settings, connector, key, store, counts, pending, storage, frames, media)
        )
    # Магазины, у которых коннектора в коде больше нет: показываем, чтобы их можно было погасить.
    for key, store in sorted(stores.items()):
        rows.append(_store_row(settings, None, key, store, counts, pending, storage, frames, media))
    return rows


async def _row_for_store(
    session: AsyncSession,
    settings: Settings,
    store: ShopStore,
    storage: StorageProvider | None = None,
) -> AdminShopStoreRow:
    counts = await _product_counts(session, store_id=store.id)
    pending = await _pending_nodes(session, store_id=store.id)
    frames = await _frame_counts(session, store_id=store.id)
    media = await _media_counts(session, store_id=store.id)
    key = store.connector_key
    return _store_row(
        settings, CONNECTORS.get(key), key, store, counts, pending, storage, frames, media
    )


def _store_row(
    settings: Settings,
    connector: Any,
    key: str,
    store: ShopStore | None,
    counts: dict[int, dict[ShopProductStatus, int]],
    pending: dict[int, int],
    storage: StorageProvider | None = None,
    frames: dict[int, tuple[int, int]] | None = None,
    media: dict[int, tuple[int, int, int, int]] | None = None,
) -> AdminShopStoreRow:
    by_status = counts.get(store.id, {}) if store is not None else {}
    analyzed, eligible = (frames or {}).get(store.id, (0, 0)) if store is not None else (0, 0)
    media_done, media_total, media_pending, media_dead = (
        (media or {}).get(store.id, (0, 0, 0, 0)) if store is not None else (0, 0, 0, 0)
    )
    if connector is not None:
        network = _network_of(connector)
        display_name = str(getattr(connector, "display_name", "") or key)
        external_id = str(getattr(connector, "external_id", "") or "")
        placement = _placement_of(connector)
    elif store is not None:
        # Строка без коннектора в коде (магазин сняли из реестра, каталог остался).
        network = store.network
        display_name = store.name
        external_id = store.external_id
        placement = store.placement
    else:  # pragma: no cover — вызывающие дают либо коннектор, либо строку
        raise ValueError(f"shop admin: neither connector nor store row for {key!r}")
    if store is not None:
        # Что уже правили из CRM (размещение) и что уточнила сеть (id) — из строки.
        external_id = store.external_id
        placement = store.placement
    return AdminShopStoreRow(
        connector_key=key,
        network=network,
        display_name=display_name,
        external_id=external_id,
        placement=placement,
        env_disabled=connector_env_disabled(settings, key),
        enabled=store.enabled if store is not None else None,
        store_id=store.id if store is not None else None,
        name=store.name if store is not None else None,
        last_sync_at=store.last_sync_at if store is not None else None,
        last_sync_stats=dict(store.last_sync_stats) if store and store.last_sync_stats else None,
        counts=AdminShopProductCounts(
            active=by_status.get(ShopProductStatus.ACTIVE, 0),
            unmapped=by_status.get(ShopProductStatus.UNMAPPED, 0),
            hidden=by_status.get(ShopProductStatus.HIDDEN, 0),
            sold_out=by_status.get(ShopProductStatus.SOLD_OUT, 0),
            frames_analyzed=analyzed,
            frames_eligible=eligible,
            media_done=media_done,
            media_total=media_total,
            media_pending=media_pending,
            media_dead=media_dead,
        ),
        cities=list(store.cities or []) if store is not None else [],
        pending_nodes=pending.get(store.id, 0) if store is not None else 0,
        ready_for_feed=bool(store.ready_for_feed) if store is not None else False,
        ready_for_feed_at=store.ready_for_feed_at if store is not None else None,
        media_backfill=dict(store.media_backfill) if store and store.media_backfill else None,
        # D-0.45: что сейчас увидит человек в шапке экрана магазина.
        logo_wide_url=(
            storage.url(store.logo_wide_key)
            if storage is not None and store is not None and store.logo_wide_key
            else None
        ),
    )


async def _product_counts(
    session: AsyncSession, *, store_id: int | None = None
) -> dict[int, dict[ShopProductStatus, int]]:
    stmt = select(ShopProduct.store_id, ShopProduct.status, func.count()).group_by(
        ShopProduct.store_id, ShopProduct.status
    )
    if store_id is not None:
        stmt = stmt.where(ShopProduct.store_id == store_id)
    out: dict[int, dict[ShopProductStatus, int]] = {}
    for sid, status, n in (await session.execute(stmt)).all():
        out.setdefault(int(sid), {})[status] = int(n)
    return out


async def _frame_counts(
    session: AsyncSession, *, store_id: int | None = None
) -> dict[int, tuple[int, int]]:
    """D-0.46: по магазину (проанализировано, подходит) среди активных карточек с ≥ 2 кадрами.
    «Проанализировано» — есть `order` в `frame_analysis` (без сверки набора кадров: для CRM
    хватает приблизительно, точную применимость считает `shop_frames.analysis_order`)."""
    eligible = func.jsonb_array_length(ShopProduct.pictures) >= 2
    analyzed = func.count().filter(ShopProduct.frame_analysis.has_key("order"))
    stmt = (
        select(ShopProduct.store_id, analyzed, func.count())
        .where(ShopProduct.status == ShopProductStatus.ACTIVE, eligible)
        .group_by(ShopProduct.store_id)
    )
    if store_id is not None:
        stmt = stmt.where(ShopProduct.store_id == store_id)
    return {
        int(sid): (int(done), int(total))
        for sid, done, total in (await session.execute(stmt)).all()
    }


async def _media_counts(
    session: AsyncSession, *, store_id: int | None = None
) -> dict[int, tuple[int, int, int, int]]:
    """D-0.48: по магазину (обработано кадров, всего кадров, карточек с необработанными кадрами,
    кадров, которые не скачались `MEDIA_DEAD_AFTER` раз).

    Считается по самим `pictures`, а не по счётчику прогона: обработанный кадр — словарь с
    `preview_key`, необработанный — голая строка или запись со счётчиком неудач
    (`services/shop_media.py`, `shop_sync_service.media_fails`). Счётчик в колонке разошёлся бы с
    реальностью на первой же ошибке скачивания, а кадры — не разойдутся. Мёртвые кадры входят и
    в «всего», и в «карточек с необработанными»: прогресс честно не доходит до 100 %, а отдельное
    число объясняет, почему.
    """
    # Запрос собран целиком, а не склейкой по условию: весь текст — литерал, значения приходят
    # параметрами, и `:sid IS NULL` вместо ветки в питоне избавляет от конкатенации SQL.
    processed = backfill.PROCESSED_SQL
    sql = text(
        "SELECT p.store_id,"  # noqa: S608 — предикат из константы модуля, не из данных
        "  COALESCE(SUM((SELECT count(*) FROM jsonb_array_elements(p.pictures) e"
        f"     WHERE {processed})), 0) AS done,"
        "  COALESCE(SUM(jsonb_array_length(p.pictures)), 0) AS total,"
        "  count(*) FILTER (WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(p.pictures) e"
        f"     WHERE NOT {processed})) AS pending,"
        "  COALESCE(SUM((SELECT count(*) FROM jsonb_array_elements(p.pictures) e"
        f"     WHERE NOT {processed} AND jsonb_typeof(e) = 'object'"
        "       AND COALESCE((e->>'fails')::int, 0) >= :dead_after)), 0) AS dead"
        " FROM shop_products p"
        " WHERE p.status = ANY(:statuses)"
        "   AND (CAST(:sid AS bigint) IS NULL OR p.store_id = CAST(:sid AS bigint))"
        " GROUP BY p.store_id"
    ).bindparams(
        statuses=[s.value for s in backfill.TARGET_STATUSES],
        sid=store_id,
        dead_after=MEDIA_DEAD_AFTER,
    )
    return {
        int(row.store_id): (
            int(row.done or 0),
            int(row.total or 0),
            int(row.pending or 0),
            int(row.dead or 0),
        )
        for row in (await session.execute(sql)).all()
    }


async def _pending_nodes(session: AsyncSession, *, store_id: int | None = None) -> dict[int, int]:
    stmt = (
        select(ShopCategoryMap.store_id, func.count())
        .where(ShopCategoryMap.status == ShopCategoryMapStatus.PENDING)
        .group_by(ShopCategoryMap.store_id)
    )
    if store_id is not None:
        stmt = stmt.where(ShopCategoryMap.store_id == store_id)
    return {int(sid): int(n) for sid, n in (await session.execute(stmt)).all()}


# ── Рубильник / города / размещение ───────────────────────────────────────────────────────────


async def patch_store(
    session: AsyncSession,
    settings: Settings,
    *,
    connector_key: str,
    data: AdminShopStorePatch,
    moderator_id: int,
    moderator_ip: str | None,
    storage: StorageProvider | None = None,
) -> AdminShopStoreRow:
    key = _connector_key(connector_key)
    store = await session.scalar(
        select(ShopStore).where(ShopStore.connector_key == key).with_for_update()
    )
    if store is None:
        if key not in CONNECTORS:
            raise AppError("shop_store_not_found", "Такого магазина нет.", 404)
        raise AppError(
            "shop_store_not_synced",
            "Магазин ещё не снимался: строки в базе нет, править нечего. "
            "Сначала запустите снятие фида.",
            409,
        )
    if data.enabled is True and connector_env_disabled(settings, key):
        raise AppError(
            "shop_store_env_disabled",
            "Магазин выключен окружением (SHOP_DISABLED_CONNECTORS). Из CRM его не включить: "
            "сначала уберите ключ из переменной и перезапустите бэк.",
            409,
        )
    changes: list[str] = []
    if data.cities is not None:
        unknown = [c for c in data.cities if c not in SUPPORTED_CITIES]
        if unknown:
            raise AppError(
                "unknown_city",
                "Город не из списка приложения: " + ", ".join(unknown) + ".",
                400,
            )
        if list(data.cities) != list(store.cities or []):
            changes.append(f"cities={','.join(store.cities or []) or '-'}→{','.join(data.cities)}")
        store.cities = list(data.cities)
    if data.placement is not None:
        if data.placement != store.placement:
            changes.append(f"placement={store.placement.value}→{data.placement.value}")
        store.placement = data.placement
    if changes:
        # QA 21.09, дефект 7 (= security L-5): города и размещение двигают, ЧТО видно в ленте
        # (город — таргет D-0.28, размещение переносит каталог между Shop и Kids). Отдельного
        # действия не заводим: строка в журнале одна на «магазин правили из CRM».
        audit_service.record(
            session,
            AdminAuditAction.SHOP_STORE_TOGGLED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="shop_store",
            target_id=store.id,
            reason=f"{key}: " + " ".join(changes),
        )
        _log.info("admin shop: store %s %s mod=%s", key, " ".join(changes), moderator_id)

    if data.ready_for_feed is False and store.ready_for_feed:
        # D-0.48: разрешение одноразовое. Последнее слово за базой (триггер
        # `shop_store_ready_one_way`), но отвечать модератору 500-кой от триггера нельзя —
        # объясняем здесь.
        raise AppError(
            "shop_store_ready_is_one_way",
            "Магазин уже выпущен в ленту, снять эту отметку нельзя: его товары могли попасть "
            "людям в сохранённое и в гардероб. Чтобы убрать каталог из ленты, выключите магазин "
            "(рубильник «Включён») — это обратимо.",
            409,
        )
    if data.ready_for_feed is True and not store.ready_for_feed:
        store.ready_for_feed = True
        store.ready_for_feed_at = datetime.now(UTC)
        store.ready_for_feed_by = moderator_id
        audit_service.record(
            session,
            AdminAuditAction.SHOP_STORE_TOGGLED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="shop_store",
            target_id=store.id,
            reason=f"{key}: ready_for_feed=true",
        )
        _log.info("admin shop: store %s released to feed mod=%s", key, moderator_id)
    if data.enabled is not None and data.enabled != store.enabled:
        store.enabled = data.enabled
        if data.enabled:
            affected = await revive_store_products(session, store)
        else:
            affected = await hide_store_products(session, store)
        audit_service.record(
            session,
            AdminAuditAction.SHOP_STORE_TOGGLED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="shop_store",
            target_id=store.id,
            reason=f"{key}: enabled={'true' if data.enabled else 'false'} products={affected}",
        )
        _log.info(
            "admin shop: store %s enabled=%s products=%d mod=%s",
            key,
            data.enabled,
            affected,
            moderator_id,
        )
    await session.flush()
    row = await _row_for_store(session, settings, store, storage)
    await session.commit()
    return row


async def revive_store_products(session: AsyncSession, store: ShopStore) -> int:
    """Магазин включили обратно: HIDDEN-карточки возвращаются в жизнь одним UPDATE.

    Со смапленной категорией → ACTIVE, без неё → UNMAPPED; те, кого не было в двух последних
    снятиях, и распроданные по фиду (`available = false`, M10) → SOLD_OUT (иначе до следующего
    снятия в ленте висел бы распроданный товар).
    Карточки узлов, которые модератор пометил IGNORED, остаются HIDDEN (D-0.35), и карточки с
    записанной причиной исключения (`exclusion_reason`: бельё, носки, кривая ссылка) — тоже:
    раньше их было не отличить, и они оживали до ближайшего снятия (QA 21.09, дефект 8).
    """
    ignored = (
        select(ShopCategoryMap.external_category_id)
        .where(
            ShopCategoryMap.store_id == store.id,
            ShopCategoryMap.status == ShopCategoryMapStatus.IGNORED,
        )
        .scalar_subquery()
    )
    result = await session.execute(
        update(ShopProduct)
        .where(
            ShopProduct.store_id == store.id,
            ShopProduct.status == ShopProductStatus.HIDDEN,
            ShopProduct.exclusion_reason.is_(None),
            (ShopProduct.external_category_id.is_(None))
            | (ShopProduct.external_category_id.not_in(ignored)),
        )
        .values(
            status=case(
                (
                    ShopProduct.missing_streak >= SOLD_OUT_AFTER_MISSES,
                    _st(ShopProductStatus.SOLD_OUT),
                ),
                # M10: распроданная по фиду (`available`, пишет снятие) — как в самом снятии:
                # SOLD_OUT, если категория есть; без категории остаётся UNMAPPED (узел в очереди).
                (
                    ShopProduct.category_key.is_not(None) & ShopProduct.available.is_(False),
                    _st(ShopProductStatus.SOLD_OUT),
                ),
                (ShopProduct.category_key.is_not(None), _st(ShopProductStatus.ACTIVE)),
                else_=_st(ShopProductStatus.UNMAPPED),
            )
        )
    )
    return int(cast("CursorResult[Any]", result).rowcount or 0)


# ── Ручное снятие ─────────────────────────────────────────────────────────────────────────────


async def _locked_store(session: AsyncSession, connector_key: str) -> tuple[str, ShopStore]:
    key = _connector_key(connector_key)
    store = await session.scalar(
        select(ShopStore).where(ShopStore.connector_key == key).with_for_update()
    )
    if store is None:
        if key not in CONNECTORS:
            raise AppError("shop_store_not_found", "Такого магазина нет.", 404)
        raise AppError(
            "shop_store_not_synced",
            "Магазин ещё не снимался: строки в базе нет. Сначала запустите снятие фида.",
            409,
        )
    return key, store


async def request_media_backfill(
    session: AsyncSession,
    settings: Settings,
    *,
    connector_key: str,
    action: str,
    moderator_id: int,
    moderator_ip: str | None,
    storage: StorageProvider | None = None,
) -> AdminShopStoreRow:
    """D-0.48: запустить / остановить / продолжить прогон «обработать все фото магазина».

    Сама обработка идёт кроном (`workers/shop.shop_media_backfill_tick`), здесь только
    переключается состояние: ручка, которая ставила бы задачи сама, положила бы в общую
    медиа-очередь весь каталог одним запросом — ровно то, от чего пейсинг и защищает.
    """
    key = _connector_key(connector_key)
    store = await session.scalar(
        select(ShopStore).where(ShopStore.connector_key == key).with_for_update()
    )
    if store is None:
        if key not in CONNECTORS:
            raise AppError("shop_store_not_found", "Такого магазина нет.", 404)
        raise AppError(
            "shop_store_not_synced",
            "Магазин ещё не снимался: обрабатывать нечего. Сначала запустите снятие фида.",
            409,
        )
    if action in {"start", "resume"} and connector_env_disabled(settings, key):
        raise AppError(
            "shop_store_env_disabled",
            "Магазин выключен окружением (SHOP_DISABLED_CONNECTORS): обработку не запустить.",
            409,
        )
    if action == "start":
        if backfill.is_running(store):
            raise AppError(
                "shop_media_backfill_running",
                "Обработка этого магазина уже идёт. Остановите её, если нужно начать заново.",
                409,
            )
        backfill.start(store, moderator_id=moderator_id)
    elif action == "resume":
        state = backfill.state_of(store)
        if state.get("status") != backfill.PAUSED:
            raise AppError(
                "shop_media_backfill_not_paused",
                "Продолжать нечего: обработка не на паузе.",
                409,
            )
        backfill.resume(store)
    elif action == "stop":
        if not backfill.is_running(store):
            raise AppError(
                "shop_media_backfill_not_running", "Обработка этого магазина не идёт.", 409
            )
        backfill.stop(store, reason="moderator")
    else:  # pragma: no cover — значение validate'ит схема
        raise AppError("bad_action", "Неизвестное действие.", 400)
    audit_service.record(
        session,
        AdminAuditAction.SHOP_STORE_TOGGLED,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="shop_store",
        target_id=store.id,
        reason=f"{key}: media_backfill={action}",
    )
    _log.info("admin shop: store %s media_backfill=%s mod=%s", key, action, moderator_id)
    await session.flush()
    row = await _row_for_store(session, settings, store, storage)
    await session.commit()
    return row


async def request_sync(
    session: AsyncSession,
    settings: Settings,
    *,
    connector_key: str,
    enqueue: SyncEnqueuer,
    moderator_id: int,
    moderator_ip: str | None,
    redis: Redis | None = None,
) -> bool:
    """Поставить `shop_sync_store` из CRM. Строка магазина не обязательна: первое снятие её и
    создаст. Env-выключенный коннектор не ставим (409): воркер спрятал бы каталог и вышел, а
    модератор ждал бы товаров.

    Снятие уже идёт (живой Valkey-лок) → тоже 409 (QA 21.09, дефект 6 = security L-3). Раньше
    второй клик получал 202, а задача молча выходила по локу: модератор ждал результата,
    которого не будет. Недоступный Valkey не запрещает постановку — тогда её всё равно не
    примет arq, и ответ будет 503 с внятным кодом.

    Порядок: сначала очередь, потом журнал своей транзакцией. Обратный порядок дал бы запись
    «запрошено» без задачи, если arq откажет.
    """
    key = _connector_key(connector_key)
    if key not in CONNECTORS:
        raise AppError("shop_store_not_found", "Такого магазина нет.", 404)
    if connector_env_disabled(settings, key):
        raise AppError(
            "shop_store_env_disabled",
            "Магазин выключен окружением (SHOP_DISABLED_CONNECTORS): снятие фида не запустить.",
            409,
        )
    if await _sync_running(redis, key):
        raise AppError(
            "shop_sync_running",
            "Снятие этого фида уже идёт. Дождитесь результата — он появится в «последнем снятии».",
            409,
        )
    queued = await enqueue(key)
    if not queued:
        raise AppError(
            "shop_sync_not_queued", "Очередь задач не приняла снятие. Попробуйте ещё раз.", 503
        )
    store_id = await session.scalar(select(ShopStore.id).where(ShopStore.connector_key == key))
    audit_service.record(
        session,
        AdminAuditAction.SHOP_SYNC_REQUESTED,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="shop_store",
        target_id=store_id,
        reason=key,
    )
    await session.commit()
    _log.info("admin shop: sync requested for %s by mod=%s", key, moderator_id)
    return True


async def _sync_running(redis: Redis | None, connector_key: str) -> bool:
    """Держит ли кто-то лок снятия этого коннектора. Valkey недоступен → «не знаем», не мешаем."""
    if redis is None:
        return False
    try:
        return bool(await redis.exists(sync_lock_key(connector_key)))
    except Exception:  # noqa: BLE001 — недоступный брокер не повод отказывать модератору
        _log.warning("admin shop: sync lock check skipped for %s (Valkey)", connector_key)
        return False


# ── Очередь узлов ─────────────────────────────────────────────────────────────────────────────


async def list_category_map(
    session: AsyncSession,
    *,
    connector_key: str | None,
    status: ShopCategoryMapStatus | None,
    page: int,
    limit: int,
) -> AdminShopCategoryMapOut:
    """Страница узлов + справочник атомиков. Порядок: больше товаров — выше (очередь режется по
    объёму, как `unmapped_nodes` в статистике снятия), потом по id, чтобы страницы не плыли."""
    limit = min(max(limit, 1), MAP_PAGE_MAX)
    page = max(page, 1)

    products_count = (
        select(func.count())
        .where(
            ShopProduct.store_id == ShopCategoryMap.store_id,
            ShopProduct.external_category_id == ShopCategoryMap.external_category_id,
        )
        .correlate(ShopCategoryMap)
        .scalar_subquery()
    )
    base = select(ShopCategoryMap, ShopStore, products_count.label("products_count")).join(
        ShopStore, ShopStore.id == ShopCategoryMap.store_id
    )
    if connector_key:
        base = base.where(ShopStore.connector_key == _connector_key(connector_key))
    if status is not None:
        base = base.where(ShopCategoryMap.status == status)

    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    result = await session.execute(
        base.order_by(products_count.desc(), ShopCategoryMap.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    triples = [(row, store, int(n or 0)) for row, store, n in result.all()]
    examples = await _node_examples(
        session, [(r.store_id, r.external_category_id) for r, _, _ in triples]
    )
    rows = [
        _map_row(row, store, n, examples.get((row.store_id, row.external_category_id), []))
        for row, store, n in triples
    ]
    categories = (
        await session.scalars(select(Category).order_by(Category.sort_order, Category.key))
    ).all()
    return AdminShopCategoryMapOut(
        rows=rows,
        total=total,
        page=page,
        limit=limit,
        groups=[CategoryGroupRead(**g) for g in CATEGORY_GROUPS],
        categories=[CategoryRead.model_validate(c) for c in categories],
    )


async def _node_examples(
    session: AsyncSession, nodes: list[tuple[int, str]]
) -> dict[tuple[int, str], list[str]]:
    """До `EXAMPLES_PER_NODE` названий на узел одним запросом (оконная нумерация по узлу)."""
    if not nodes:
        return {}
    store_ids = sorted({sid for sid, _ in nodes})
    node_ids = sorted({nid for _, nid in nodes})
    rn = (
        func.row_number()
        .over(
            partition_by=(ShopProduct.store_id, ShopProduct.external_category_id),
            order_by=ShopProduct.id.asc(),
        )
        .label("rn")
    )
    inner = (
        select(ShopProduct.store_id, ShopProduct.external_category_id, ShopProduct.title, rn)
        .where(
            ShopProduct.store_id.in_(store_ids),
            ShopProduct.external_category_id.in_(node_ids),
        )
        .subquery()
    )
    stmt = select(inner.c.store_id, inner.c.external_category_id, inner.c.title).where(
        inner.c.rn <= EXAMPLES_PER_NODE
    )
    wanted = set(nodes)
    out: dict[tuple[int, str], list[str]] = {}
    for sid, nid, title in (await session.execute(stmt)).all():
        pair = (int(sid), str(nid))
        if pair in wanted:
            out.setdefault(pair, []).append(str(title))
    return out


def _map_row(
    row: ShopCategoryMap, store: ShopStore, products_count: int, examples: list[str]
) -> AdminShopCategoryMapRow:
    connector = CONNECTORS.get(store.connector_key)
    display_name = (
        str(getattr(connector, "display_name", "") or store.name) if connector else store.name
    )
    return AdminShopCategoryMapRow(
        id=row.id,
        store_id=row.store_id,
        connector_key=store.connector_key,
        display_name=display_name,
        external_category_id=row.external_category_id,
        external_path=row.external_path,
        category_key=row.category_key,
        status=row.status,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        updated_at=row.updated_at,
        products_count=products_count,
        examples=list(examples),
    )


async def decide_category_map(
    session: AsyncSession,
    settings: Settings,
    *,
    map_id: int,
    category_key: str | None,
    moderator_id: int,
    moderator_ip: str | None,
) -> AdminShopCategoryMapDecideOut:
    """Решение по узлу: атомик → MANUAL, null → IGNORED. Применяется к карточкам узла сразу.

    MANUAL: `category_key` карточкам узла, У КОТОРЫХ атомик не пришёл из слова названия
    (`category_from_title`, QA 21.09, дефект 2): у Zarina узел — подсказка группы, в одном узле
    лежат юбки, куртки и джинсы, и решение «этот узел — юбки» не должно переклеивать куртку.
    Статус — ACTIVE, если магазин живой (CRM + env), иначе HIDDEN; распроданные (SOLD_OUT или
    два пропуска) остаются SOLD_OUT; карточки с `exclusion_reason` (бельё, носки — D-0.35) не
    оживают вовсе (дефект 8).
    IGNORED: карточки узла → HIDDEN (D-0.35), `category_key` у них не трогаем — следующее
    снятие пройдёт по узлу и поступит так же.

    Решение можно менять сколько угодно раз (в том числе поверх AUTO и своего же MANUAL):
    снятие фида читает карту и сильнее словаря коннектора (`_resolve_category`).
    """
    row = await session.scalar(
        select(ShopCategoryMap).where(ShopCategoryMap.id == map_id).with_for_update()
    )
    if row is None:
        raise AppError("shop_category_map_not_found", "Такого узла нет.", 404)
    store = await session.get(ShopStore, row.store_id)
    if store is None:  # FK CASCADE делает это невозможным, но mypy и здравый смысл просят
        raise AppError("shop_store_not_found", "Магазин узла не найден.", 404)

    if category_key is not None:
        exists = await session.scalar(select(Category.id).where(Category.key == category_key))
        if exists is None:
            raise AppError(
                "unknown_category",
                f"Категории {category_key} нет в справочнике: выберите атомик из списка.",
                400,
            )

    now = datetime.now(UTC)
    row.category_key = category_key
    row.status = (
        ShopCategoryMapStatus.MANUAL if category_key is not None else ShopCategoryMapStatus.IGNORED
    )
    row.decided_by = moderator_id
    row.decided_at = now

    node_filter = (
        ShopProduct.store_id == row.store_id,
        ShopProduct.external_category_id == row.external_category_id,
    )
    if category_key is not None:
        live = _store_is_live(settings, store)
        result = await session.execute(
            update(ShopProduct)
            .where(
                *node_filter,
                ShopProduct.category_from_title.is_(False),
                ShopProduct.exclusion_reason.is_(None),
            )
            .values(
                category_key=category_key,
                status=case(
                    (
                        (ShopProduct.status == ShopProductStatus.SOLD_OUT)
                        | (ShopProduct.missing_streak >= SOLD_OUT_AFTER_MISSES)
                        # M10: UNMAPPED-карточка, распроданная по фиду, не оживает в ACTIVE.
                        | ShopProduct.available.is_(False),
                        _st(ShopProductStatus.SOLD_OUT),
                    ),
                    else_=_st(ShopProductStatus.ACTIVE if live else ShopProductStatus.HIDDEN),
                ),
            )
        )
    else:
        result = await session.execute(
            update(ShopProduct)
            .where(*node_filter, ShopProduct.status != ShopProductStatus.HIDDEN)
            .values(status=ShopProductStatus.HIDDEN)
        )
    affected = int(cast("CursorResult[Any]", result).rowcount or 0)

    audit_service.record(
        session,
        AdminAuditAction.SHOP_CATEGORY_DECIDED,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="shop_category_map",
        target_id=row.id,
        reason=f"{store.connector_key}:{row.external_category_id} -> {category_key or 'ignored'}"
        f" products={affected}",
    )
    await session.flush()
    # `updated_at` (onupdate=now()) после flush помечен к перечитке; в async-сессии ленивая
    # подгрузка при сборке ответа = MissingGreenlet, поэтому перечитываем явно.
    await session.refresh(row)
    count = int(await session.scalar(select(func.count()).where(*node_filter)) or 0)
    examples = await _node_examples(session, [(row.store_id, row.external_category_id)])
    out = AdminShopCategoryMapDecideOut(
        row=_map_row(row, store, count, examples.get((row.store_id, row.external_category_id), [])),
        products_affected=affected,
    )
    await session.commit()
    _log.info(
        "admin shop: node %s/%s -> %s products=%d mod=%s",
        store.connector_key,
        row.external_category_id,
        category_key or "ignored",
        affected,
        moderator_id,
    )
    return out


# ── порядок кадров: бюджет в сутки (D-0.46, владелец 23.09) ─────────────────────────────────


async def frames_status(session: AsyncSession, settings: Settings) -> AdminShopFramesOut:
    st = await shop_frames.frames_status(session, settings)
    counts = await _frame_counts(session)
    pending = sum(max(eligible - analyzed, 0) for analyzed, eligible in counts.values())
    return AdminShopFramesOut(
        budget_usd=st.budget_usd,
        spent_today_usd=round(st.spent_today_usd, 4),
        in_flight_positions=st.in_flight_positions,
        pending_positions=pending,
        active=st.active,
        env_enabled=st.env_enabled,
        position_usd=round(st.position_usd, 5),
        model=st.model,
    )


def _usd(cents: int | None) -> str:
    return "unset" if cents is None else f"${cents / 100:.2f}"


async def set_frames_budget(
    session: AsyncSession,
    *,
    budget_usd: float | None,
    moderator_id: int,
    moderator_ip: str | None,
) -> None:
    """Доллары → центы (целая колонка `money_settings`). Коммитит `money_tables`.

    Security 24.09 (M-4): ручка двигает реальный расход (до $1000 в сутки на Anthropic), поэтому
    журнал обязателен, как у снятия фида и решения по узлу: кто, откуда, старое → новое значение.
    Строка аудита добавляется ДО `set_frames_budget_cents` — его коммит уносит её в той же
    транзакции, что и само значение (D-113: действие без записи или запись без действия врут).
    Пишем и «без изменений»: попытка поднять бюджет тем же числом — тоже вопрос «кто и когда»."""
    cents = None if budget_usd is None else int(round(budget_usd * 100))
    old = await money_tables.get_frames_budget_cents(session)
    audit_service.record(
        session,
        AdminAuditAction.SHOP_FRAMES_BUDGET,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="money_setting",
        target_id=None,
        reason=f"{money_tables.FRAMES_BUDGET_KEY}: {_usd(old)} -> {_usd(cents)}",
        amount=cents,
    )
    await money_tables.set_frames_budget_cents(session, cents)
    _log.info(
        "shop frames: daily budget %s -> %s by moderator %s", _usd(old), _usd(cents), moderator_id
    )
