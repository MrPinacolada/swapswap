"""Уборка осиротевших кадров магазинов в S3 (роадмап Shop §7 п.7, построено 23.09).

Откуда сироты. Ключ превью — `shop/<store>/<product>/<sha256(src)[:16]>.<ext>` плюс полоса
`-band.png` рядом (`services/shop_media.picture_key`). Магазин меняет адрес кадра — снятие
кладёт в `pictures` новый `src` голой строкой, старая обработанная запись выпадает
(`shop_sync_service.merge_pictures`), а её объекты в бакете не удаляет никто. Love Republic после
перехода на полноразмерные фото оставил 4 381 превью на 2 403 карточки — почти вдвое.

Что считается сиротой. Ключ под `shop/<store_id>/`, который (а) не упомянут ни в одном элементе
`pictures` этого магазина как `preview_key` или `band_key` и (б) старше grace-окна. Окно
обязательно: медиа-задача пишет объект ДО коммита своей строки, и без окна свежий кадр, который
дописывается прямо сейчас, выглядел бы сиротой.

Что НЕ трогаем. Логотипы лежат под `shop/stores/…` — это другой префикс, `list_keys("shop/<int>/")`
их не видит. Кадры карточек в любом статусе (HIDDEN, SOLD_OUT) — не сироты: строка жива, кадр
упомянут, товар может вернуться.

Сухой прогон по умолчанию (`shop_media_orphan_delete = False`): удаление в общем бакете
необратимо, и первый запуск на проде обязан показать цифры, а не удалить их. Формат строки лога
один и тот же в обоих режимах — `shop-media orphans: store=… listed=… referenced=… orphans=…
deleted=… dry_run=…` — чтобы выгрузки «до» и «после» включения сравнивались грепом.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.shop import ShopStore
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.shop.media")


async def referenced_keys(session: AsyncSession, store_id: int) -> set[str]:
    """Все `preview_key` и `band_key` из `pictures` карточек магазина — любого статуса."""
    rows = (
        await session.execute(
            text(
                "SELECT e->>'preview_key' AS p, e->>'band_key' AS b"
                " FROM shop_products sp, jsonb_array_elements(sp.pictures) e"
                " WHERE sp.store_id = :sid AND jsonb_typeof(e) = 'object'"
            ).bindparams(sid=store_id)
        )
    ).all()
    out: set[str] = set()
    for p, b in rows:
        if p:
            out.add(str(p))
        if b:
            out.add(str(b))
    return out


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=UTC)


async def sweep_store(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    *,
    store_id: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Один магазин: перечислить, вычесть упомянутое и свежее, удалить (если разрешено)."""
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(hours=settings.shop_media_orphan_grace_hours)
    listed = await storage.list_keys(f"shop/{store_id}/")
    referenced = await referenced_keys(session, store_id)
    orphans = [
        key for key, modified in listed if key not in referenced and _aware(modified) < cutoff
    ]
    deleted = 0
    if settings.shop_media_orphan_delete:
        for key in orphans:
            try:
                await storage.delete(key)
                deleted += 1
            except Exception:  # noqa: BLE001 — best-effort, доберём следующим прогоном
                _log.warning("shop-media: failed to delete orphan %s", key)
    result = {
        "store_id": store_id,
        "listed": len(listed),
        "referenced": len(referenced),
        "orphans": len(orphans),
        "deleted": deleted,
        "dry_run": not settings.shop_media_orphan_delete,
    }
    _log.info(
        "shop-media orphans: store=%s listed=%d referenced=%d orphans=%d deleted=%d dry_run=%s",
        store_id,
        result["listed"],
        result["referenced"],
        result["orphans"],
        deleted,
        result["dry_run"],
    )
    return result


async def sweep(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Все магазины по очереди, каждый в своей сессии: падение на одном не отменяет остальных."""
    async with sm() as session:
        store_ids = list(await session.scalars(select(ShopStore.id).order_by(ShopStore.id)))
    totals = {"stores": 0, "listed": 0, "orphans": 0, "deleted": 0}
    for store_id in store_ids:
        try:
            async with sm() as session:
                r = await sweep_store(session, storage, settings, store_id=store_id, now=now)
        except Exception as exc:  # noqa: BLE001 — один магазин не должен ронять уборку
            _log.warning(
                "shop-media: orphan sweep failed for store %s (%s)", store_id, type(exc).__name__
            )
            continue
        totals["stores"] += 1
        totals["listed"] += int(r["listed"])
        totals["orphans"] += int(r["orphans"])
        totals["deleted"] += int(r["deleted"])
    return totals
