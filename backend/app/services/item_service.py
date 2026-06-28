"""Item creation + re-submit. Photos are processed (EXIF-strip/resize/validate) and
uploaded BEFORE the row is created; the item starts PENDING and moderation is enqueued
by the caller."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services import analytics
from app.services.images import process_image
from app.services.storage import StorageProvider, storage_key


async def _store_photos(
    storage: StorageProvider, photos_raw: list[bytes], max_dim: int
) -> list[str]:
    keys: list[str] = []
    for raw in photos_raw:
        data, content_type, ext = process_image(raw, max_dim)  # raises InvalidImage on bad input
        key = storage_key(ext)
        await storage.put(key, data, content_type)
        keys.append(key)
    return keys


async def create_item(
    session: AsyncSession,
    *,
    owner: User,
    category_id: int,
    title: str,
    description: str | None,
    declared_condition: ItemCondition,
    condition_note: str | None,
    photos_raw: list[bytes],
    district: str | None,
    lat: float | None,
    lon: float | None,
    storage: StorageProvider,
    max_dim: int,
) -> Item:
    category = await session.get(Category, category_id)
    if category is None:
        raise AppError("category_not_found", "Категория не найдена.", 422)

    keys = await _store_photos(storage, photos_raw, max_dim)
    item = Item(
        owner_id=owner.id,
        category_id=category_id,
        photos=keys,
        title=title.strip(),
        description=description.strip() if description else None,
        # B-05: user-declared condition (immutable); moderation sets the effective one + price.
        declared_condition=declared_condition,
        condition_note=condition_note,
        district=district or owner.district,
        lat=lat if lat is not None else owner.lat,
        lon=lon if lon is not None else owner.lon,
        status=ItemStatus.PENDING,
    )
    session.add(item)
    await session.flush()
    analytics.emit(session, "item_uploaded", item_id=item.id, props={"category_id": category_id})
    return item


async def resubmit_item(
    session: AsyncSession,
    *,
    item_id: int,
    owner_id: int,
    photos_raw: list[bytes],
    storage: StorageProvider,
    max_dim: int,
    max_resubmits: int,
) -> Item:
    item = await session.get(Item, item_id, with_for_update=True)
    if item is None or item.owner_id != owner_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # Resubmit from REJECTED or NEEDS_REVIEW (owner re-photographs instead of waiting on the
    # manual queue, D-27). Same max-2 counter either way.
    if item.status not in (ItemStatus.REJECTED, ItemStatus.NEEDS_REVIEW):
        raise AppError("not_rejected", "Эту вещь нельзя загрузить заново.", 409)
    if item.resubmit_count >= max_resubmits:
        raise AppError("resubmit_limit", "Эта вещь не подходит для SWAP. Попробуй другую.", 422)

    item.photos = await _store_photos(storage, photos_raw, max_dim)
    item.resubmit_count += 1
    item.status = ItemStatus.PENDING
    item.rejected_reason = None
    item.condition = None
    item.price_points = None
    await session.flush()
    return item
