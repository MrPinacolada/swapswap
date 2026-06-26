"""Items + feed. Thin router; logic in services. Upload is multipart (files + form
fields). Static paths (/feed, /mine) are declared before /{item_id}."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import select

from app.api.deps import CurrentUser, EnqueueDep, SessionDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.schemas.item import FeedItemRead, ItemRead
from app.services import item_service
from app.services.geo import distance_bucket, feed_districts
from app.services.storage import StorageProvider

router = APIRouter(prefix="/items", tags=["items"])
_settings = get_settings()


def _to_read(item: Item, storage: StorageProvider) -> ItemRead:
    return ItemRead.model_validate(item).model_copy(
        update={"photos": [storage.url(k) for k in item.photos]}
    )


async def _read_photos(photos: list[UploadFile]) -> list[bytes]:
    if not photos or len(photos) > _settings.max_photos:
        raise AppError("invalid_photos", f"Нужно от 1 до {_settings.max_photos} фото.", 422)
    raws: list[bytes] = []
    for upload in photos:
        raw = await upload.read()
        if len(raw) > _settings.max_photo_bytes:
            raise AppError("photo_too_large", "Это фото слишком большое. Попробуй другое.", 422)
        raws.append(raw)
    return raws


def _validate_title(title: str) -> str:
    cleaned = title.strip()
    if not 1 <= len(cleaned) <= 60:
        raise AppError("invalid_title", "Название: от 1 до 60 символов.", 422)
    return cleaned


@router.post("", response_model=ItemRead, status_code=201)
async def create_item(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: EnqueueDep,
    photos: Annotated[list[UploadFile], File()],
    category_id: Annotated[int, Form()],
    title: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
    district: Annotated[str | None, Form()] = None,
    lat: Annotated[float | None, Form()] = None,
    lon: Annotated[float | None, Form()] = None,
) -> ItemRead:
    raws = await _read_photos(photos)
    item = await item_service.create_item(
        session,
        owner=user,
        category_id=category_id,
        title=_validate_title(title),
        description=description,
        photos_raw=raws,
        district=district,
        lat=lat,
        lon=lon,
        storage=storage,
        max_dim=_settings.image_max_dimension,
    )
    await session.commit()
    await enqueue(item.id)
    return _to_read(item, storage)


@router.post("/{item_id}/resubmit", response_model=ItemRead)
async def resubmit_item(
    item_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: EnqueueDep,
    photos: Annotated[list[UploadFile], File()],
) -> ItemRead:
    raws = await _read_photos(photos)
    item = await item_service.resubmit_item(
        session,
        item_id=item_id,
        owner_id=user.id,
        photos_raw=raws,
        storage=storage,
        max_dim=_settings.image_max_dimension,
        max_resubmits=2,
    )
    await session.commit()
    await enqueue(item.id)
    return _to_read(item, storage)


@router.get("/feed", response_model=list[FeedItemRead])
async def feed(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    cursor: int | None = None,
    limit: int = 20,
) -> list[FeedItemRead]:
    limit = min(max(limit, 1), 50)
    districts = feed_districts(user.district)
    if not districts:
        return []
    stmt = (
        select(Item, Category.name)
        .join(Category, Category.id == Item.category_id)
        .where(
            Item.status == ItemStatus.ACTIVE,
            Item.owner_id != user.id,
            Item.district.in_(districts),
        )
    )
    if cursor is not None:
        stmt = stmt.where(Item.id < cursor)
    stmt = stmt.order_by(Item.id.desc()).limit(limit)
    rows = (await session.execute(stmt)).all()
    return [
        FeedItemRead(
            id=item.id,
            title=item.title,
            photos=[storage.url(item.photos[0])] if item.photos else [],
            price_points=item.price_points or 0,
            condition=item.condition,
            distance_bucket=distance_bucket(user.district, item.district),
            category_name=category_name,
        )
        for item, category_name in rows
    ]


@router.get("/mine", response_model=list[ItemRead])
async def my_items(user: CurrentUser, session: SessionDep, storage: StorageDep) -> list[ItemRead]:
    rows = await session.scalars(
        select(Item).where(Item.owner_id == user.id).order_by(Item.id.desc())
    )
    return [_to_read(item, storage) for item in rows]


@router.get("/{item_id}", response_model=ItemRead)
async def get_item(item_id: int, session: SessionDep, storage: StorageDep) -> ItemRead:
    item = await session.get(Item, item_id)
    if item is None:
        raise AppError("not_found", "Вещь не найдена.", 404)
    return _to_read(item, storage)
