"""ARQ-задачи SWAP Shop (08-ui-final §1.4): снятие фидов и медиа товаров.

- `shop_sync_all(ctx)` — крон раз в сутки в `shop_sync_hour_utc`:10. Спит, пока
  `shop_feed_enabled` выключен. Сам ничего не качает: ставит `shop_sync_store` на КАЖДЫЙ коннектор
  реестра (и выключенный тоже — его каталог надо спрятать), по задаче на магазин, чтобы у каждой
  был свой бюджет времени и своя запись в `last_sync_stats`.
- `shop_sync_store(ctx, connector_key)` — одно снятие магазина; её же ставит CRM для ручного
  запуска. Под Valkey-локом (SET NX EX): крон и ручной запуск в одну минуту не должны применять
  один фид дважды.
- `shop_media(ctx, product_id)` — превью + полоса (D-0.20) для одной карточки; едет в очередь
  медиа (`arq_media_queue`, D-142), отдельно от снятия и модерации: пачка в тысячи картинок не
  должна задерживать ни публикацию вещей, ни следующий фид.

Сеть — только у адаптера коннектора (`fetch_store` / `fetch_catalog`) и у скачивания картинок;
секреты сетей живут в адаптерах и в лог не попадают: здесь логируются ключ коннектора, счётчики и
тип исключения.

Логика снятия (`sync_store`) отделена от ARQ-обёрток и принимает пакет коннекторов объектом
(`ShopPackage`): тесты подставляют фейковый с in-memory продуктами. Реальный пакет подключается
`load_shop_package()` через `importlib`, потому что писался параллельно и на момент этого модуля
его в дереве нет; статический импорт уронил бы весь воркер (модерацию, таймауты сделок) при
отсутствии одного пакета.
"""

from __future__ import annotations

import importlib
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.logging_setup import _known_secrets
from app.core.redis import redis as core_redis
from app.models.enums import ShopNetwork, ShopPlacement
from app.models.shop import ShopStore
from app.services import (
    ops_notify,
    shop_features,
    shop_frames,
    shop_logo,
    shop_media_backfill,
    shop_media_orphans,
)
from app.services import shop_sync_service as svc
from app.services.shop_media import (
    DOWNLOAD_TIMEOUT_SEC,
    FEED_PREFETCH_FRAMES,
    guarded_client,
    make_fetch,
    make_fetch_meta,
    make_head,
    process_product_media,
)
from app.services.shop_sync_service import SyncStats, sync_lock_key
from app.services.storage import make_storage
from app.shop.ports import ShopPackage, StoreConnector

_log = logging.getLogger("swap.shop.sync")

JOB_SHOP_SYNC_STORE = "shop_sync_store"
JOB_SHOP_MEDIA = "shop_media"
JOB_SHOP_STORE_LOGO = "shop_store_logo"
JOB_SHOP_FRAMES_SUBMIT = "shop_frames_submit"
JOB_SHOP_FRAMES_COLLECT = "shop_frames_collect"
# Лок снятия одного магазина. TTL — страховка от упавшего держателя; нормальное снятие
# укладывается в минуты.
SYNC_LOCK_TTL_SEC = 3600
# Бюджет одной задачи снятия: Admitad отдаёт файл на десятки МБ, GdeSlon листает по 100. Больше
# общего `job_timeout` воркера (тот считан под модерацию).
SYNC_JOB_TIMEOUT_SEC = 1800
MEDIA_JOB_TIMEOUT_SEC = 300

EnqueueMedia = Callable[[int], Awaitable[None]]
EnqueueStoreLogo = Callable[[int], Awaitable[None]]


def load_shop_package() -> ShopPackage | None:
    """Реальный пакет коннекторов (`app/shop/registry.py`, `app/shop/sync.py`) → `ShopPackage`.
    None + строка в лог, если пакета ещё нет: крон отработает вхолостую, воркер живёт."""
    try:
        registry = importlib.import_module("app.shop.registry")
        sync = importlib.import_module("app.shop.sync")
    except ImportError as exc:
        _log.error("shop: connectors package unavailable (%s), sync skipped", exc)
        return None
    return ShopPackage(
        connectors=registry.CONNECTORS,
        enabled_connectors=registry.enabled_connectors,
        build_products=sync.build_products,
        adapter_for=registry.adapter_for,
    )


# `sync_lock_key` живёт в `shop_sync_service` (его читает и CRM, чтобы ответить 409 на ручное
# снятие, пока идёт текущее); имя здесь оставлено ради вызывающих, которые знали его отсюда.
__all__ = [
    "FEED_PREFETCH_FRAMES",
    "JOB_SHOP_FRAMES_COLLECT",
    "JOB_SHOP_FRAMES_SUBMIT",
    "JOB_SHOP_MEDIA",
    "JOB_SHOP_STORE_LOGO",
    "JOB_SHOP_SYNC_STORE",
    "MEDIA_JOB_TIMEOUT_SEC",
    "SYNC_JOB_TIMEOUT_SEC",
    "shop_frames_collect",
    "shop_frames_submit",
    "shop_frames_tick",
    "shop_media",
    "shop_media_backfill_tick",
    "shop_media_orphans_sweep",
    "shop_store_logo",
    "shop_sync_all",
    "shop_sync_store",
    "sync_lock_key",
    "sync_store",
]


# ── Снятие одного магазина ───────────────────────────────────────────────────────────────────


async def sync_store(
    sm: async_sessionmaker[AsyncSession],
    pkg: ShopPackage,
    connector: StoreConnector,
    settings: Settings,
    *,
    redis: Redis | None = None,
    now: datetime | None = None,
    enqueue_media: EnqueueMedia | None = None,
    enqueue_store_logo: EnqueueStoreLogo | None = None,
    enqueue_recheck: EnqueueMedia | None = None,
) -> SyncStats:
    """Одно снятие магазина от сети до `last_sync_stats`. Никогда не поднимает исключение
    наружу: ошибка ложится в `last_sync_stats.error` (строки магазина ещё нет — заводится
    минимальная, чтобы причина была видна в CRM) и в лог.

    Порядок: выключен (env или CRM) → спрятать каталог без сети; иначе сеть ВНЕ транзакции
    (магазин, каталог, нормализация), затем одна транзакция на магазин (upsert магазина под
    `FOR UPDATE`, применение снятия, статистика), и уже ПОСЛЕ коммита — медиа-задачи и тревога.
    """
    started = time.monotonic()
    now = now or datetime.now(UTC)
    key = connector.key
    stats = SyncStats()

    try:
        if svc.connector_env_disabled(settings, key) or await _crm_disabled(sm, key):
            return await _apply_disabled(sm, connector, settings, now, started)

        adapter = pkg.adapter_for(connector, settings)
        try:
            info = await adapter.fetch_store(connector.external_id)
            # Выбор фидов программы (Gloria Jeans: регион из восьми) — только если коннектор его
            # задал; без него вызов прежний, и адаптеры без аргумента `feeds` не ломаются.
            feeds = getattr(connector, "feed_names", None)
            catalog = (
                adapter.fetch_catalog(connector.external_id, feeds=feeds)
                if feeds is not None
                else adapter.fetch_catalog(connector.external_id)
            )
            raw = [offer async for offer in catalog]
        finally:
            await adapter.aclose()
        products, report = pkg.build_products(connector, raw)

        previous: dict[str, Any] | None
        async with sm() as session, session.begin():
            store = await svc.upsert_store(session, connector, info, settings=settings)
            previous = dict(store.last_sync_stats) if store.last_sync_stats else None
            stats = await svc.apply_products(session, store, products, now)
            stats.offers_total = int(report.offers_total)
            stats.duration_ms = _elapsed_ms(started)
            store.last_sync_stats = stats.as_json()
            store.last_sync_at = now
            store_id = store.id
            # D-0.45: сеть отдала новый адрес логотипа (или его ещё не забирали) — широкий вид
            # делает медиа-очередь после коммита, как и превью карточек.
            logo_needed = shop_logo.needs_wide_refresh(store)
        if info.tariffs is not None:
            _log.info("shop sync %s: tariffs=%s", key, _short(info.tariffs))
        _log.info(
            "shop sync %s: offers=%d products=%d created=%d updated=%d unchanged=%d "
            "missing=%d active=%d unmapped=%d hidden=%d sold_out=%d excluded=%s %dms",
            key,
            stats.offers_total,
            stats.products_total,
            stats.created,
            stats.updated,
            stats.unchanged,
            stats.missing,
            stats.active,
            stats.unmapped,
            stats.hidden,
            stats.sold_out,
            stats.excluded_by_reason,
            stats.duration_ms,
        )
    except Exception as exc:  # noqa: BLE001 — один магазин не должен ронять остальные
        stats.error = _safe_error(exc)
        stats.duration_ms = _elapsed_ms(started)
        _log.exception("shop sync %s failed: %s", key, type(exc).__name__)
        await _record_error(sm, connector, settings, stats, now)
        return stats

    if enqueue_recheck is not None:
        # Перепроверка кадров (§7 п.7): только карточки, которые фид обновил без смены адресов.
        for product_id in stats.media_recheck_ids:
            try:
                await enqueue_recheck(product_id)
            except Exception as exc:  # noqa: BLE001 — перепроверка догонит следующим снятием
                _log.warning(
                    "shop sync %s: enqueue recheck for product %s failed (%s)",
                    key,
                    product_id,
                    type(exc).__name__,
                )
    if enqueue_media is not None:
        for product_id in stats.media_product_ids:
            try:
                await enqueue_media(product_id)
            except Exception as exc:  # noqa: BLE001 — медиа догонит следующим снятием
                _log.warning(
                    "shop sync %s: enqueue media for product %s failed (%s)",
                    key,
                    product_id,
                    type(exc).__name__,
                )
                break

    if enqueue_store_logo is not None and logo_needed:
        try:
            await enqueue_store_logo(store_id)
        except Exception as exc:  # noqa: BLE001 — логотип догонит следующим снятием
            _log.warning("shop sync %s: enqueue store logo failed (%s)", key, type(exc).__name__)

    dropped = svc.catalog_dropped(previous, stats)
    if dropped is not None:
        prev_active, cur_active = dropped
        _log.warning(
            "shop sync %s: active catalog dropped %d -> %d (store %s)",
            key,
            prev_active,
            cur_active,
            store_id,
        )
        await ops_notify.send(
            sm,
            redis if redis is not None else core_redis,
            settings,
            event=ops_notify.OpsEvent.SHOP_CATALOG_DROP,
            entity_id=f"{key}:{now.date().isoformat()}",
            payload={"connector_key": key, "previous_active": prev_active, "active": cur_active},
        )
    return stats


async def _crm_disabled(sm: async_sessionmaker[AsyncSession], connector_key: str) -> bool:
    async with sm() as session:
        enabled = await session.scalar(
            select(ShopStore.enabled).where(ShopStore.connector_key == connector_key)
        )
    return enabled is False


async def _apply_disabled(
    sm: async_sessionmaker[AsyncSession],
    connector: StoreConnector,
    settings: Settings,
    now: datetime,
    started: float,
) -> SyncStats:
    """D-0.34: каталог выключенного магазина → HIDDEN, сеть не трогаем. Магазина ещё нет в базе →
    прятать нечего, строку без данных сети не заводим."""
    stats = SyncStats()
    async with sm() as session, session.begin():
        store = await session.scalar(
            select(ShopStore).where(ShopStore.connector_key == connector.key).with_for_update()
        )
        if store is None:
            _log.info("shop sync %s: disabled, no store row yet, nothing to hide", connector.key)
            return stats
        if svc.connector_env_disabled(settings, connector.key):
            store.enabled = False
        stats = await svc.apply_products(session, store, [], now)
        stats.duration_ms = _elapsed_ms(started)
        store.last_sync_stats = stats.as_json()
        store.last_sync_at = now
    _log.info("shop sync %s: disabled, %d product(s) hidden", connector.key, stats.hidden)
    return stats


async def _record_error(
    sm: async_sessionmaker[AsyncSession],
    connector: StoreConnector,
    settings: Settings,
    stats: SyncStats,
    now: datetime,
) -> None:
    """Положить причину падения в `last_sync_stats.error`, которую показывает CRM.

    Первое снятие падает ДО `upsert_store` (нет кредов, сеть, битый фид), и строки магазина ещё
    нет — раньше ошибка оставалась только в логе, а модератор видел «никогда не снимался» без
    причины (QA 21.09, дефект 12). Поэтому заводим минимальную строку из того, что знает сам
    коннектор (сеть о магазине ничего не сказала): каталога у неё нет, `enabled` — по env.
    """
    connector_key = connector.key
    try:
        async with sm() as session, session.begin():
            store = await session.scalar(
                select(ShopStore).where(ShopStore.connector_key == connector_key).with_for_update()
            )
            if store is None:
                store = ShopStore(
                    connector_key=connector_key,
                    network=ShopNetwork(str(connector.network).upper()),
                    external_id=str(getattr(connector, "external_id", "") or ""),
                    name=str(getattr(connector, "display_name", "") or connector_key)[:120],
                    placement=ShopPlacement(str(connector.placement).upper()),
                    enabled=not svc.connector_env_disabled(settings, connector_key),
                )
                session.add(store)
            store.last_sync_stats = stats.as_json()
            store.last_sync_at = now
    except Exception:  # noqa: BLE001 — запись ошибки не должна прятать саму ошибку
        _log.warning("shop sync %s: could not record error stats", connector_key, exc_info=True)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _safe_error(exc: BaseException) -> str:
    """Текст ошибки для `last_sync_stats.error` (его показывает CRM). Сообщение httpx может нести
    URL запроса, а у сетей с ключом в query он лежит прямо там — вырезаем известные секреты тем же
    списком, что и маскировка логов. Лог сам по себе защищён фильтром, jsonb в базе — нет."""
    text = str(exc)
    for secret in _known_secrets():
        text = text.replace(secret, "***")
    return f"{type(exc).__name__}: {text[:200]}"


def _short(value: Any, limit: int = 300) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ── ARQ ──────────────────────────────────────────────────────────────────────────────────────


def _media_enqueuer(arq_redis: Any, settings: Settings) -> EnqueueMedia:
    """Снятие фида просит только первые кадры карточки (`FEED_PREFETCH_FRAMES`). Остальные ждут
    сигнала из ленты: 50 магазинов × 2 000 карточек × 4 кадра это 400 000 обработок, из которых
    подавляющее большинство никто не откроет."""

    async def _enqueue(product_id: int) -> None:
        await arq_redis.enqueue_job(
            JOB_SHOP_MEDIA,
            product_id,
            FEED_PREFETCH_FRAMES,
            _queue_name=settings.arq_media_queue,
        )

    return _enqueue


def _recheck_enqueuer(arq_redis: Any, settings: Settings) -> EnqueueMedia:
    """Перепроверка кадров карточки, которую фид обновил без смены адресов (§7 п.7): та же
    медиа-задача с `recheck=True`, все кадры. `_job_id` на карточку и день: два снятия в сутки
    (крон + ручное из CRM) не должны спрашивать CDN дважды."""

    async def _enqueue(product_id: int) -> None:
        await arq_redis.enqueue_job(
            JOB_SHOP_MEDIA,
            product_id,
            None,
            True,
            _queue_name=settings.arq_media_queue,
            _job_id=f"shop_media:recheck:{product_id}:{datetime.now(UTC):%Y%m%d}",
        )

    return _enqueue


def _store_logo_enqueuer(arq_redis: Any, settings: Settings) -> EnqueueStoreLogo:
    """Широкий логотип магазина (D-0.45) — в очередь медиа, как превью карточек. `_job_id` на
    магазин: снятие и ручной запуск из CRM в одну минуту не должны качать логотип дважды."""

    async def _enqueue(store_id: int) -> None:
        await arq_redis.enqueue_job(
            JOB_SHOP_STORE_LOGO,
            store_id,
            _queue_name=settings.arq_media_queue,
            _job_id=f"shop_store_logo:{store_id}",
        )

    return _enqueue


async def shop_sync_all(ctx: dict[str, Any]) -> dict[str, Any]:
    """Крон: по задаче `shop_sync_store` на каждый коннектор реестра. `_job_id` с датой —
    двойной запуск крона в один день (рестарт воркера) не ставит второй комплект."""
    settings = get_settings()
    if not settings.shop_feed_enabled:
        return {"skipped": "shop_feed_disabled"}
    pkg = load_shop_package()
    if pkg is None:
        return {"skipped": "no_package"}
    today = datetime.now(UTC).date().isoformat()
    enqueued: list[str] = []
    for key in pkg.connectors:
        job = await ctx["redis"].enqueue_job(
            JOB_SHOP_SYNC_STORE, key, _job_id=f"shop_sync:{key}:{today}"
        )
        if job is not None:
            enqueued.append(key)
    _log.info("shop sync: enqueued %d of %d connector(s)", len(enqueued), len(pkg.connectors))
    return {"enqueued": enqueued}


async def shop_sync_store(ctx: dict[str, Any], connector_key: str) -> dict[str, Any]:
    """Одно снятие магазина (крон или ручной запуск из CRM). Под Valkey-локом на коннектор."""
    settings = get_settings()
    pkg = load_shop_package()
    if pkg is None:
        return {"skipped": "no_package"}
    connector = pkg.connectors.get(connector_key)
    if connector is None:
        _log.warning("shop sync: unknown connector %r", connector_key)
        return {"skipped": "unknown_connector"}
    arq_redis = ctx["redis"]
    lock = sync_lock_key(connector_key)
    if not await arq_redis.set(lock, "1", nx=True, ex=SYNC_LOCK_TTL_SEC):
        _log.info("shop sync %s: already running, skipped", connector_key)
        return {"skipped": "locked"}
    try:
        stats = await sync_store(
            SessionFactory,
            pkg,
            connector,
            settings,
            redis=core_redis,
            enqueue_media=_media_enqueuer(arq_redis, settings),
            enqueue_recheck=_recheck_enqueuer(arq_redis, settings),
            enqueue_store_logo=_store_logo_enqueuer(arq_redis, settings),
        )
    finally:
        await arq_redis.delete(lock)
    result = stats.as_json()
    result.pop("unmapped_nodes", None)  # в результате задачи (Valkey) — только числа
    # D-0.46: порядок кадров новым позициям — сразу после снятия, а не на часовом тике крона.
    # `_job_id` на магазин и день: повторный ручной запуск из CRM второй submit не ставит; сам
    # submit no-op, если партия уже летит или отправлять нечего.
    if settings.shop_frames_enabled:
        await enqueue_frames_submit(
            arq_redis, settings, job_id=f"{JOB_SHOP_FRAMES_SUBMIT}:sync:{connector_key}:{today()}"
        )
    return result


def today() -> str:
    return datetime.now(UTC).date().isoformat()


async def enqueue_frames_submit(arq_redis: Any, settings: Settings, *, job_id: str) -> None:
    await arq_redis.enqueue_job(
        JOB_SHOP_FRAMES_SUBMIT, _queue_name=settings.arq_media_queue, _job_id=job_id
    )


async def shop_store_logo(ctx: dict[str, Any], store_id: int) -> dict[str, bool]:
    """Широкий логотип магазина из логотипа сети (D-0.45, `services/shop_logo.py`). Тот же
    защищённый скачиватель, что у превью: SSRF-гард на адресе, потолок байт, только image/*."""
    # SSRF-гард на каждом переходе редиректа — `shop_media.guard_request`.
    async with guarded_client(DOWNLOAD_TIMEOUT_SEC) as client:
        updated = await shop_logo.refresh_store_logo(
            SessionFactory,
            ctx["storage"],
            store_id,
            fetch=make_fetch(client, max_bytes=shop_logo.MAX_LOGO_BYTES),
        )
    return {"updated": updated}


async def shop_media(
    ctx: dict[str, Any], product_id: int, limit: int | None = None, recheck: bool = False
) -> dict[str, int]:
    """Превью + полоса для карточки. Идемпотентно по `src` (`services/shop_media.py`).

    `limit` — сколько первых кадров карточки обработать. Снятие фида ставит задачу с
    `FEED_PREFETCH_FRAMES` (первые кадры, которые человек видит сразу), остальные едут по
    сигналу из ленты — когда он тапнул за вторым фото (`POST /shop/products/{id}/photos`).
    Старый вызов без аргумента (задача, поставленная прошлой версией бэка) означает «все»."""
    settings = get_settings()

    # SSRF-гард на каждом переходе редиректа — `shop_media.guard_request`.
    async with guarded_client(DOWNLOAD_TIMEOUT_SEC) as client:
        processed = await process_product_media(
            SessionFactory,
            ctx["storage"],
            product_id,
            fetch=make_fetch(client, max_bytes=settings.max_photo_bytes),
            max_dim=settings.image_max_dimension,
            limit=limit,
            recheck=recheck,
            head=make_head(client),
            fetch_meta=make_fetch_meta(client, max_bytes=settings.max_photo_bytes),
        )
    return {"processed": processed}


# ── Порядок кадров от нейронки (D-0.46, `services/shop_frames.py`) ────────────────────────────


async def shop_frames_submit(ctx: dict[str, Any], limit: int | None = None) -> dict[str, Any]:
    """Собрать партию позиций без актуальной перестановки и отправить в Message Batches. Крон
    основного воркера кладёт эту задачу в медиа-очередь (Pillow ужимает кадры — не место
    основной очереди, D-142). `_job_id` — одна такая задача в очереди за раз. Гейт — бюджет из
    CRM поверх env-флага (`shop_frames.is_active`, владелец 23.09)."""
    settings = get_settings()
    async with SessionFactory() as session:
        if not await shop_frames.is_active(session, settings):
            return {"skipped": "inactive"}

    # SSRF-гард на каждом переходе редиректа — `shop_media.guard_request`.
    async with guarded_client(DOWNLOAD_TIMEOUT_SEC) as client:
        batch = await shop_frames.submit_batch(
            SessionFactory,
            ctx["storage"],
            settings,
            fetch=make_fetch(client, max_bytes=settings.max_photo_bytes),
            limit=limit,
        )
    if batch is None:
        return {"submitted": 0}
    return {"submitted": len(batch.items), "batch_id": batch.batch_id}


async def shop_frames_collect(ctx: dict[str, Any]) -> dict[str, Any]:
    """Опросить партии в полёте и применить результаты; переставленным позициям дослать
    превью первых кадров нового порядка. Гейта по бюджету/флагу НЕТ намеренно: партия в полёте
    уже оплачена, и остановка бюджета из CRM не должна её потерять — без партий проход пустой."""
    settings = get_settings()
    arq_redis = ctx["redis"]

    async def _enqueue(product_id: int, limit: int) -> None:
        await arq_redis.enqueue_job(
            JOB_SHOP_MEDIA, product_id, limit, _queue_name=settings.arq_media_queue
        )

    async def _next_batch(batch_id: str) -> None:
        # Партия собрана → следующая сразу, не дожидаясь часового тика: бэклог каталога
        # (первое включение, новый магазин) уезжает партиями по `SHOP_FRAMES_MAX_PER_BATCH`
        # одна за другой в пределах дневного бюджета. `_job_id` по партии — без дублей.
        await enqueue_frames_submit(
            arq_redis, settings, job_id=f"{JOB_SHOP_FRAMES_SUBMIT}:after:{batch_id}"
        )

    return await shop_frames.collect_batches(
        SessionFactory, settings, enqueue_media=_enqueue, enqueue_submit=_next_batch
    )


async def shop_frames_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Крон основного воркера: раз в 10 минут кладёт `collect` в медиа-очередь, а в начале
    каждого часа ещё и `submit` (страховка: обычно submit ставят конец снятия и конец партии).
    Обе задачи идемпотентны: `submit` no-op при партии в полёте, `collect` без партий — пустой
    проход. Гейт — `shop_frames.is_active` (бюджет CRM поверх env-флага)."""
    settings = get_settings()
    async with SessionFactory() as session:
        if not await shop_frames.is_active(session, settings):
            return {"skipped": "inactive"}
    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%d%H%M")
    await ctx["redis"].enqueue_job(
        JOB_SHOP_FRAMES_COLLECT,
        _queue_name=settings.arq_media_queue,
        _job_id=f"{JOB_SHOP_FRAMES_COLLECT}:{stamp}",
    )
    submitted = False
    if now.minute < 10:
        await ctx["redis"].enqueue_job(
            JOB_SHOP_FRAMES_SUBMIT,
            _queue_name=settings.arq_media_queue,
            _job_id=f"{JOB_SHOP_FRAMES_SUBMIT}:{now.strftime('%Y%m%d%H')}",
        )
        submitted = True
    return {"collect": True, "submit": submitted}


async def shop_media_backfill_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Крон основного воркера (D-0.48): шаг прогона «обработать все фото» по каждому магазину,
    где он запущен из CRM.

    Пейсинг — по ГЛУБИНЕ медиа-очереди (`services/shop_media_backfill`): спрашиваем `zcard` и
    докладываем порцию, только пока очередь короче цели. Мастер-флагом ленты НЕ гейтится
    намеренно: каталог готовят ДО того, как ленту включают людям (тот же довод, что у раздела
    CRM в `api/admin_shop.py`).
    """
    settings = get_settings()
    # `ctx["redis"]` — это ArqRedis (клиент redis-py + `enqueue_job`), поэтому типизируем как Any,
    # как это делают `_media_enqueuer` и соседи.
    arq_redis: Any = ctx["redis"]

    async def _depth() -> int:
        return int(await arq_redis.zcard(f"arq:queue:{settings.arq_media_queue}") or 0)

    async def _enqueue(product_id: int, limit: int | None) -> None:
        await arq_redis.enqueue_job(
            JOB_SHOP_MEDIA,
            product_id,
            limit,
            _queue_name=settings.arq_media_queue,
            # Свой неймспейс: ночное снятие ставит те же карточки без `_job_id`, и общий ключ
            # дедупа съедал бы одну из двух постановок.
            _job_id=f"shop_media_backfill:{product_id}",
        )

    return await shop_media_backfill.tick(
        SessionFactory,
        settings,
        enqueue=_enqueue,
        queue_depth=_depth,
        store_is_live=lambda store: (
            bool(store.enabled) and not svc.connector_env_disabled(settings, store.connector_key)
        ),
    )


async def shop_media_orphans_sweep(ctx: dict[str, Any]) -> dict[str, int]:
    """Крон основного воркера (роадмап Shop §7 п.7): уборка осиротевших кадров магазинов в S3.
    Раз в сутки после ночного снятия и ретеншна; сухой прогон, пока владелец не включил
    `SHOP_MEDIA_ORPHAN_DELETE` (см. `services/shop_media_orphans`)."""
    settings = get_settings()
    storage = ctx.get("storage") or make_storage(settings)
    result = await shop_media_orphans.sweep(SessionFactory, storage, settings)
    # Кэш атрибутов по картинке (план ленты 25.09, Ф3): записи, на которые давно не ссылается
    # ни одна живая позиция, уходят в тот же проход (license 25.09 п. 4). Сбой уборки кэша не
    # отменяет уборку S3.
    try:
        async with SessionFactory() as session, session.begin():
            result["attr_cache_deleted"] = await shop_features.gc_attr_cache(session, settings)
    except Exception as exc:  # noqa: BLE001
        _log.warning("shop attr cache gc failed: %s", type(exc).__name__)
    return result
