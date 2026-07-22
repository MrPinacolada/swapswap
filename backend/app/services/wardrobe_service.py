"""Wardrobe CRUD (D-66): add own / from-feed garments, toggle background, mini-tag, delete, retry.

Photos are private wardrobe/ SNAPSHOTS — a FEED_ITEM copies the source Item's photo + title at
add-time, so the wardrobe survives the item leaving the feed / the D-15 purge / a deleted Item.
Thin service: the router commits and enqueues bg-removal after a fresh add / retry.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import (
    BgStatus,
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
    source Item. `max_dim` is unused today (byte-copy of the clean source) but kept for symmetry."""
    _ = max_dim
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

    # Snapshot the source's first photo into a private wardrobe/ key (byte-copy — already EXIF-clean
    # and resized; no re-encode). Title + group inherit as a snapshot too.
    src_key = item.photos[0]
    data = await storage.get(src_key)
    ext = src_key.rsplit(".", 1)[-1] if "." in src_key else "jpg"
    content_type = "image/png" if ext == "png" else "image/jpeg"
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
