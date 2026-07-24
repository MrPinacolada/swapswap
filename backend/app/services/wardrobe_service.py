"""Wardrobe CRUD (D-66): add own / from-feed garments, toggle background, mini-tag, delete, retry.

Photos are private wardrobe/ SNAPSHOTS — a FEED_ITEM copies the source Item's photo + title at
add-time, so the wardrobe survives the item leaving the feed / the D-15 purge / a deleted Item.
Thin service: the router commits and enqueues bg-removal after a fresh add / retry.
"""

from __future__ import annotations

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    BgStatus,
    DealStatus,
    ItemStatus,
    WardrobeDisplayMode,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.wardrobe_item import WardrobeItem
from app.services.images import process_image
from app.services.storage import StorageProvider, storage_key

# Feed statuses the user could never have seen a photo for → can't snapshot into a wardrobe.
_NOT_ADDABLE = (ItemStatus.PENDING, ItemStatus.NEEDS_REVIEW, ItemStatus.REJECTED)


async def _own_count(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.count())
        .select_from(WardrobeItem)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
    )
    return total or 0


async def add_own_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    photo_raw: bytes,
    group_key: str | None,
    title: str | None,
    max_own_items: int,
    max_dim: int,
) -> WardrobeItem:
    if await _own_count(session, user_id) >= max_own_items:
        raise AppError("wardrobe_full", f"В гардеробе уже {max_own_items} своих вещей.", 422)
    data, content_type, ext = process_image(photo_raw, max_dim)  # raises InvalidImage on bad input
    key = storage_key(ext, "wardrobe")
    await storage.put(key, data, content_type)
    wi = WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.OWN,
        original_photo_key=key,
        group_key=group_key,
        title=title.strip() if title else None,
        bg_status=BgStatus.PENDING,
    )
    session.add(wi)
    await session.flush()
    return wi


async def add_feed_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    item_id: int,
    max_dim: int,
) -> tuple[WardrobeItem, bool]:
    """Idempotent (partial unique on user+item for FEED_ITEM): returns (item, created) so the caller
    enqueues bg-removal only on a fresh add. Photo + title are snapshots — independent of the
    source Item."""
    existing = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.item_id == item_id,
            WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
        )
    )
    if existing is not None:
        return existing, False

    item = await session.get(Item, item_id)
    if item is None or not item.photos:
        raise AppError("item_not_found", "Вещь не найдена.", 404)
    if item.status in _NOT_ADDABLE:
        raise AppError("item_not_addable", "Эту вещь пока нельзя добавить в гардероб.", 422)

    # Snapshot the source's first photo into a private wardrobe/ key. Prod stores S3 KEYS in
    # item.photos → read from storage; dev-seed / legacy rows may hold an external URL → fetch it
    # (prod never hits that branch — photos are keys, not user-supplied URLs). Normalise through
    # process_image (validate + EXIF-strip + resize) so the wardrobe copy is format-independent.
    # Any unreadable source (bad/purged key, unreachable URL, non-image) → graceful 422, not a 500.
    src = item.photos[0]
    try:
        if src.startswith(("http://", "https://")):
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(src)
                resp.raise_for_status()
                raw = resp.content
        else:
            raw = await storage.get(src)
        data, content_type, ext = process_image(raw, max_dim)
    except Exception as exc:  # noqa: BLE001 — bad/purged key (botocore ClientError), unreachable
        # URL, or non-image → graceful 422 (the source photo is out of our control), never a 500.
        raise AppError(
            "item_not_addable", "Не получилось перенести фото этой вещи в гардероб.", 422
        ) from exc
    key = storage_key(ext, "wardrobe")
    await storage.put(key, data, content_type)

    category = await session.get(Category, item.category_id)
    wi = WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.FEED_ITEM,
        item_id=item_id,
        original_photo_key=key,
        group_key=category.group_key if category else None,
        title=item.title,
        bg_status=BgStatus.PENDING,
    )
    session.add(wi)
    await session.flush()
    return wi, True


async def list_items(session: AsyncSession, *, user_id: int) -> list[WardrobeItem]:
    rows = await session.scalars(
        select(WardrobeItem)
        .where(WardrobeItem.user_id == user_id)
        .order_by(WardrobeItem.id.desc())
    )
    return list(rows)


async def given_away_item_ids(session: AsyncSession, *, user_id: int) -> set[int]:
    """item_ids of FEED-source items THIS user gave away (was giver + deal COMPLETED + item
    HANDED_OVER) → drives the grey/«Отдана» wardrobe plaque (wardrobe.md §7.4). Receiver-side rows
    never enter the set (keys on Deal.giver_id), so a thing you RECEIVED is never marked."""
    rows = await session.scalars(
        select(Deal.item_id)
        .join(Item, Item.id == Deal.item_id)
        .where(
            Deal.giver_id == user_id,
            Deal.status == DealStatus.COMPLETED,
            Item.status == ItemStatus.HANDED_OVER,
        )
    )
    return set(rows)


async def _owned(session: AsyncSession, user_id: int, wardrobe_item_id: int) -> WardrobeItem:
    wi = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
    if wi is None or wi.user_id != user_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    return wi


async def set_display_mode(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, mode: WardrobeDisplayMode
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    wi.display_mode = mode
    return wi


async def set_group(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, group_key: str
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    wi.group_key = group_key
    return wi


async def delete_item(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, wardrobe_item_id: int
) -> None:
    wi = await _owned(session, user_id, wardrobe_item_id)
    # wardrobe/ objects are private copies (both the snapshot original and the cutout) → safe to
    # delete. LookItem FKs CASCADE, so slots free automatically.
    keys = {wi.original_photo_key}
    if wi.cutout_photo_key and wi.cutout_photo_key != wi.original_photo_key:
        keys.add(wi.cutout_photo_key)
    await session.delete(wi)
    for key in keys:
        await storage.delete(key)


async def retry_bg_removal(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, max_retries: int
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    if wi.bg_status != BgStatus.FAILED:
        raise AppError("bg_not_failed", "Фон не требует повторной обработки.", 409)
    if wi.bg_retry_count >= max_retries:
        raise AppError("bg_retry_limit", "Попытки убрать фон закончились.", 422)
    wi.bg_retry_count += 1
    wi.bg_status = BgStatus.PENDING
    wi.cutout_photo_key = None
    return wi


def display_key(wi: WardrobeItem) -> str:
    """The effective photo key: the cutout only when AUTO + DONE + a real cutout exists, else the
    original (a FAILED / stub / ORIGINAL-toggle item always shows its original)."""
    if (
        wi.display_mode == WardrobeDisplayMode.AUTO
        and wi.bg_status == BgStatus.DONE
        and wi.cutout_photo_key is not None
        and wi.cutout_photo_key != wi.original_photo_key
    ):
        return wi.cutout_photo_key
    return wi.original_photo_key


def has_cutout(wi: WardrobeItem) -> bool:
    return wi.cutout_photo_key is not None and wi.cutout_photo_key != wi.original_photo_key
