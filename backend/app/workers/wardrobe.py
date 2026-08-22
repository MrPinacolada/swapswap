"""ARQ task: self-host background removal for one WardrobeItem (D-66).

Idempotent — a re-run (crash replay / double enqueue) never re-processes a non-PENDING item. A
failed cutout is never fatal: bg_status→FAILED and the UI falls back to the original photo. The slow
CPU inference runs OUTSIDE any transaction, capped to one at a time (RAM: the box is shared, 8 GB).
Provider is built once in the worker startup ctx (stub | onnx, kill-switch BG_REMOVAL_PROVIDER).

Logic lives in `process_bg_removal(sm, ...)` (testable with a memory session/storage); the ARQ
`remove_background(ctx, id)` is a thin wrapper over the module SessionFactory (mirrors moderation).
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models.enums import BgStatus
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics
from app.services.bg_removal import BgRemovalProvider
from app.services.storage import StorageProvider, storage_key

# One inference at a time per worker process — caps the RAM peak regardless of ARQ max_jobs (the
# owner's 8 GB box already runs postgres+valkey+backend). Excess jobs queue on the semaphore.
_BG_SEMAPHORE = asyncio.Semaphore(1)


async def process_bg_removal(
    sm: async_sessionmaker[AsyncSession],
    provider: BgRemovalProvider,
    storage: StorageProvider,
    wardrobe_item_id: int,
    timeout_sec: int | None = None,
) -> None:
    # 1) Read the work to do WITHOUT holding a row lock across the slow inference.
    async with sm() as session:
        item = await session.get(WardrobeItem, wardrobe_item_id)
        if item is None or item.bg_status != BgStatus.PENDING:
            return  # gone / already DONE|FAILED (idempotent)
        original_key = item.original_photo_key

    original = await storage.get(original_key)

    # 2) Slow CPU inference, serialized (semaphore) и вне транзакции/локов, ПОД ТАЙМАУТОМ.
    # Прод-инцидент 2026-08-16: обычная вырезка идёт 1-2с, но одна задача уехала на 134с —
    # семафор всё это время держал очередь, а юзер смотрел на бесконечный шимер. Настройка
    # bg_removal_timeout_sec существовала с самого начала и НИГДЕ не применялась. Патология
    # обязана падать быстро: FAILED → интерфейс честно показывает оригинал и даёт «повторить».
    try:
        async with _BG_SEMAPHORE:
            if timeout_sec is not None and timeout_sec > 0:
                async with asyncio.timeout(timeout_sec):
                    cutout = await provider.remove_background(image=original)
            else:
                cutout = await provider.remove_background(image=original)
    except (Exception, asyncio.CancelledError):  # noqa: BLE001 — фейл/таймаут → FAILED, UI на оригинале
        # CancelledError ловим намеренно: asyncio.timeout отменяет задачу изнутри, и без этого
        # отмена ушла бы наверх, оставив вещь в PENDING навсегда (тот самый вечный шимер).
        await _mark_failed(sm, wardrobe_item_id)
        return

    if cutout is None:  # stub / no-op — reuse the original as the "cutout"
        cutout_key = original_key
    else:
        cutout_key = storage_key("png", "wardrobe")
        await storage.put(cutout_key, cutout, "image/png")

    # 3) Commit under a row lock, re-checking PENDING (a concurrent run must not clobber DONE).
    async with sm() as session, session.begin():
        item = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
        if item is None or item.bg_status != BgStatus.PENDING:
            return
        item.cutout_photo_key = cutout_key
        item.bg_status = BgStatus.DONE


async def _mark_failed(sm: async_sessionmaker[AsyncSession], wardrobe_item_id: int) -> None:
    """FAILED is a fallback, not fatal — the item stays fully usable on its original photo. Does NOT
    touch bg_retry_count (that counts MANUAL retries, capped in the API retry endpoint)."""
    async with sm() as session, session.begin():
        item = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
        if item is not None and item.bg_status == BgStatus.PENDING:
            item.bg_status = BgStatus.FAILED
            # D-115: провал вырезки — единственный измеримый признак КАЧЕСТВА исходника. Источник
            # кадра на строке не хранится, так что привязать провал к камере поимённо нельзя —
            # но линия по дням отвечает на главный вопрос: подскочила ли доля провалов после
            # выката камеры. Домашний кадр на ковре режется хуже галерейного, и если это станет
            # массовым, увидим здесь, а не по жалобам.
            analytics.emit(session, "wardrobe_bg_failed")


async def remove_background(ctx: dict[str, Any], wardrobe_item_id: int) -> None:
    await process_bg_removal(
        SessionFactory,
        ctx["bg_removal_provider"],
        ctx["storage"],
        wardrobe_item_id,
        timeout_sec=get_settings().bg_removal_timeout_sec,
    )
