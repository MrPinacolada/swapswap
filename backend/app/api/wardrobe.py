"""Wardrobe (D-66): personal closet — add own / feed garments into a private, bg-removed collection.
Thin router; logic in wardrobe_service. The whole feature sits behind WARDROBE_ENABLED (staged
rollout, like Kids D-58): when off, every route 404s so it's invisible to users."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile

from app.api.deps import BgRemovalEnqueueDep, CurrentUser, SessionDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.wardrobe_item import WardrobeItem
from app.schemas.wardrobe import (
    AddFeedItemIn,
    CreateLookIn,
    LookItemRead,
    LookRead,
    RenameLookIn,
    SetDisplayModeIn,
    SetGroupIn,
    SetLookItemIn,
    WardrobeItemRead,
)
from app.services import look_service, wardrobe_service
from app.services.storage import StorageProvider

_settings = get_settings()


def require_wardrobe_enabled() -> None:
    if not get_settings().wardrobe_enabled:  # read live — flip WARDROBE_ENABLED without a redeploy
        raise AppError("not_found", "Не найдено.", 404)


router = APIRouter(
    prefix="/wardrobe",
    tags=["wardrobe"],
    dependencies=[Depends(require_wardrobe_enabled)],
)


def _to_read(wi: WardrobeItem, storage: StorageProvider) -> WardrobeItemRead:
    return WardrobeItemRead(
        id=wi.id,
        source_type=wi.source_type,
        item_id=wi.item_id,
        title=wi.title,
        group_key=wi.group_key,
        bg_status=wi.bg_status,
        display_mode=wi.display_mode,
        has_cutout=wardrobe_service.has_cutout(wi),
        photo=storage.url(wardrobe_service.display_key(wi)),
    )


def _look_to_read(
    look: Look,
    members: list[tuple[LookItem, WardrobeItem]],
    storage: StorageProvider,
) -> LookRead:
    return LookRead(
        id=look.id,
        title=look.title,
        items=[LookItemRead(slot=li.slot, item=_to_read(wi, storage)) for li, wi in members],
    )


@router.post("/items", response_model=WardrobeItemRead, status_code=201)
async def add_own_item(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
    photo: Annotated[UploadFile, File()],
    group_key: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
) -> WardrobeItemRead:
    raw = await photo.read()
    if not raw or len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Нужно фото до 8 МБ.", 422)
    wi = await wardrobe_service.add_own_item(
        session,
        storage,
        user_id=user.id,
        photo_raw=raw,
        group_key=group_key,
        title=title,
        max_own_items=_settings.wardrobe_max_own_items,
        max_dim=_settings.image_max_dimension,
    )
    await session.commit()
    await enqueue_bg(wi.id)
    return _to_read(wi, storage)


@router.post("/items/from-feed", response_model=WardrobeItemRead, status_code=201)
async def add_feed_item(
    body: AddFeedItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> WardrobeItemRead:
    wi, created = await wardrobe_service.add_feed_item(
        session,
        storage,
        user_id=user.id,
        item_id=body.item_id,
        max_dim=_settings.image_max_dimension,
    )
    await session.commit()
    if created:  # idempotent re-add returns the existing row without re-processing
        await enqueue_bg(wi.id)
    return _to_read(wi, storage)


@router.get("/items", response_model=list[WardrobeItemRead])
async def list_items(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[WardrobeItemRead]:
    items = await wardrobe_service.list_items(session, user_id=user.id)
    return [_to_read(wi, storage) for wi in items]


@router.patch("/items/{wardrobe_item_id}/display-mode", response_model=WardrobeItemRead)
async def set_display_mode(
    wardrobe_item_id: int,
    body: SetDisplayModeIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_display_mode(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, mode=body.display_mode
    )
    await session.commit()
    return _to_read(wi, storage)


@router.patch("/items/{wardrobe_item_id}/group", response_model=WardrobeItemRead)
async def set_group(
    wardrobe_item_id: int,
    body: SetGroupIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.set_group(
        session, user_id=user.id, wardrobe_item_id=wardrobe_item_id, group_key=body.group_key
    )
    await session.commit()
    return _to_read(wi, storage)


@router.delete("/items/{wardrobe_item_id}", status_code=204, response_class=Response)
async def delete_item(
    wardrobe_item_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    await wardrobe_service.delete_item(
        session, storage, user_id=user.id, wardrobe_item_id=wardrobe_item_id
    )
    await session.commit()
    return Response(status_code=204)


@router.post("/items/{wardrobe_item_id}/retry-bg-removal", response_model=WardrobeItemRead)
async def retry_bg_removal(
    wardrobe_item_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> WardrobeItemRead:
    wi = await wardrobe_service.retry_bg_removal(
        session,
        user_id=user.id,
        wardrobe_item_id=wardrobe_item_id,
        max_retries=_settings.bg_removal_max_retries,
    )
    await session.commit()
    await enqueue_bg(wi.id)
    return _to_read(wi, storage)


# ---- Looks: compose garments into slotted outfits (D-66). Try-on is a separate later slice. ----


async def _read_look(session: SessionDep, storage: StorageProvider, look: Look) -> LookRead:
    members = await look_service.members_for(session, [look.id])
    return _look_to_read(look, members.get(look.id, []), storage)


@router.post("/looks", response_model=LookRead, status_code=201)
async def create_look(
    body: CreateLookIn, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    look = await look_service.create_look(
        session, user_id=user.id, title=body.title, max_looks=_settings.wardrobe_max_looks
    )
    await session.commit()
    return _look_to_read(look, [], storage)  # freshly created → no members yet


@router.get("/looks", response_model=list[LookRead])
async def list_looks(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[LookRead]:
    looks = await look_service.list_looks(session, user_id=user.id)
    members = await look_service.members_for(session, [look.id for look in looks])
    return [_look_to_read(look, members.get(look.id, []), storage) for look in looks]


@router.get("/looks/{look_id}", response_model=LookRead)
async def get_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> LookRead:
    look = await look_service.get_look(session, user_id=user.id, look_id=look_id)
    return await _read_look(session, storage, look)


@router.patch("/looks/{look_id}", response_model=LookRead)
async def rename_look(
    look_id: int,
    body: RenameLookIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.rename_look(
        session, user_id=user.id, look_id=look_id, title=body.title
    )
    await session.commit()
    return await _read_look(session, storage, look)


@router.delete("/looks/{look_id}", status_code=204, response_class=Response)
async def delete_look(
    look_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    await look_service.delete_look(session, user_id=user.id, look_id=look_id)
    await session.commit()
    return Response(status_code=204)


@router.put("/looks/{look_id}/items", response_model=LookRead)
async def set_look_item(
    look_id: int,
    body: SetLookItemIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.set_item(
        session,
        user_id=user.id,
        look_id=look_id,
        wardrobe_item_id=body.wardrobe_item_id,
        slot=body.slot,
        max_accessories=_settings.wardrobe_max_accessories_per_look,
    )
    await session.commit()
    return await _read_look(session, storage, look)


@router.delete("/looks/{look_id}/items/{wardrobe_item_id}", response_model=LookRead)
async def remove_look_item(
    look_id: int,
    wardrobe_item_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> LookRead:
    look = await look_service.remove_item(
        session, user_id=user.id, look_id=look_id, wardrobe_item_id=wardrobe_item_id
    )
    await session.commit()
    return await _read_look(session, storage, look)
