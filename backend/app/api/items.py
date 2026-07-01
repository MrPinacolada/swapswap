"""Items + feed. Thin router; logic in services. Upload is multipart (files + form
fields). Static paths (/feed, /mine) are declared before /{item_id}."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import exists, select

from app.api.deps import (
    ActiveUser,
    CurrentUser,
    EnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import enforce_request
from app.models.category import Category
from app.models.enums import DealStatus, ItemCondition, ItemStatus
from app.models.item import Item
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.schemas.deal import DealRead
from app.schemas.item import FeedItemRead, ItemRead
from app.services import deal_service, item_service, push_service
from app.services.geo import distance_bucket, feed_districts
from app.services.storage import StorageProvider
from app.ws.manager import manager

router = APIRouter(prefix="/items", tags=["items"])
_settings = get_settings()


def _client_ip(request: Request) -> str:
    # Direct peer; behind nginx run uvicorn --proxy-headers so this is the real client.
    return request.client.host if request.client else "unknown"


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


def _validate_description(description: str | None) -> str | None:
    if description is None:
        return None
    cleaned = description.strip()
    if len(cleaned) > 2000:  # storage-DoS guard (Sprint 2 security finding)
        raise AppError("description_too_long", "Описание: не больше 2000 символов.", 422)
    return cleaned or None


def _validate_condition_note(note: str | None) -> str | None:
    """B-05: optional «что стоит знать» about the condition. ≤80 (UX + minimization)."""
    if note is None:
        return None
    cleaned = note.strip()
    if len(cleaned) > 80:
        raise AppError("condition_note_too_long", "Заметка о состоянии: до 80 символов.", 422)
    return cleaned or None


def _require_trans_border_consent(user: User) -> None:
    """Upload/resubmit send the photo to a FOREIGN moderation provider (Gemini, ст.12). With-
    out trans-border consent (D-28/D-29) the photo must not leave РФ → 422 until granted."""
    if not user.trans_border_consent:
        raise AppError(
            "trans_border_consent_required",
            "Чтобы публиковать вещи, нужно согласие на проверку фото сервисом модерации.",
            422,
        )


@router.post("", response_model=ItemRead, status_code=201)
async def create_item(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: EnqueueDep,
    photos: Annotated[list[UploadFile], File()],
    category_id: Annotated[int, Form()],
    title: Annotated[str, Form()],
    declared_condition: Annotated[ItemCondition, Form()],
    description: Annotated[str | None, Form()] = None,
    condition_note: Annotated[str | None, Form()] = None,
) -> ItemRead:
    _require_trans_border_consent(user)
    # Geo is derived from the owner's verified location, never client-supplied (geo-tamper
    # finding, Sprint 2): pass None → item_service falls back to owner.district / lat / lon.
    raws = await _read_photos(photos)
    item = await item_service.create_item(
        session,
        owner=user,
        category_id=category_id,
        title=_validate_title(title),
        description=_validate_description(description),
        declared_condition=declared_condition,  # B-05: user-declared, neuro verifies
        condition_note=_validate_condition_note(condition_note),
        photos_raw=raws,
        district=None,
        lat=None,
        lon=None,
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
    _require_trans_border_consent(user)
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


@router.post("/{item_id}/request", response_model=DealRead)
async def request_item(
    item_id: int,
    user: ActiveUser,
    request: Request,
    sm: SessionmakerDep,
    redis: RedisDep,
    storage: StorageDep,
) -> DealRead:
    """«Хочу забрать» (T1a, D-18): create a REQUESTED deal; the giver accept-gates it.
    No hold here — points freeze only when the giver accepts. Rate-limited (D-04).
    Temp-banned users are blocked (ActiveUser, D-22)."""
    await enforce_request(redis, _settings, user_id=user.id, ip=_client_ip(request))
    view = await deal_service.request(sm, user_id=user.id, item_id=item_id)
    # Realtime nudge to the giver with the requester's trust-profile for the accept-card.
    await manager.send_to_user(
        view.giver_id,
        {
            "type": "deal:requested",
            "deal_id": view.deal_id,
            "item_id": view.item_id,
            "item_title": view.item_title,
            # ISO created_at → the accept-card / DealRow «осталось ~Xч» countdown (D-39), matching
            # the /deals/incoming fetch so a WS-surfaced and a refetched request render identically.
            "created_at": view.created_at.isoformat(),
            "requester": {
                "id": user.id,
                "name": user.name,
                "avatar_url": storage.url(user.avatar_url) if user.avatar_url else None,
                "rating": user.rating,
                "deal_count": view.requester_deal_count,  # D-13: «★ x.x (N сделок)»
            },
        },
    )
    # Additive offline push (no-PD: event + deal id only, D-30).
    await push_service.notify(
        sm, user_ids=[view.giver_id], event_type="deal:requested", entity_id=view.deal_id
    )
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=DealStatus.REQUESTED,
        accepted_at=None,
    )


@router.get("/feed", response_model=list[FeedItemRead])
async def feed(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    cursor: int | None = None,
    limit: int = 20,
    category_ids: Annotated[list[int] | None, Query()] = None,
    conditions: Annotated[list[ItemCondition] | None, Query()] = None,
) -> list[FeedItemRead]:
    """Swipe feed (D-03). Optional filters (D-42): `category_ids` / `conditions` (repeated query
    params, e.g. ?category_ids=3&conditions=NEW). Both are ADDITIVE AND-clauses on top of the
    geo/status/owner/skip scope — never a replacement (a filter can't surface a cross-district or
    non-ACTIVE item). Invalid enum → 422 (Pydantic); a valid-but-unknown category id → empty."""
    limit = min(max(limit, 1), 50)
    districts = feed_districts(user.district)
    if not districts:
        return []
    # Hide left-swiped items (permanent skip). Non-ACTIVE items (PENDING_ACCEPTANCE /
    # RESERVED) are excluded by the status filter; favorites stay visible by design (D-18).
    skipped = exists().where((SwipeLeft.user_id == user.id) & (SwipeLeft.item_id == Item.id))
    stmt = (
        select(Item, Category.name)
        .join(Category, Category.id == Item.category_id)
        .where(
            Item.status == ItemStatus.ACTIVE,
            Item.owner_id != user.id,
            Item.district.in_(districts),
            ~skipped,
            # Additive filters (D-42): omitted entirely when unset, so the unfiltered path is
            # unchanged. `.in_()` supports the multi-select contract even though the UI sends one.
            *([Item.category_id.in_(category_ids)] if category_ids else []),
            *([Item.condition.in_(conditions)] if conditions else []),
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
            # B-14: all photos (presigned) so the card can do Tinder-style tap-nav + segments.
            photos=[storage.url(k) for k in item.photos],
            price_points=item.price_points or 0,
            condition=item.condition,
            defect_flags=item.defect_flags or [],
            condition_note=item.condition_note,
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
async def get_item(
    item_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> ItemRead:
    # Visibility scope (IDOR fix, Sprint 2): an ACTIVE item is public; anything else
    # (PENDING/REJECTED/RESERVED/HANDED_OVER) is visible only to its owner. 404 otherwise
    # so ids can't be enumerated to confirm a hidden item exists.
    item = await session.get(Item, item_id)
    if item is None or (item.status != ItemStatus.ACTIVE and item.owner_id != user.id):
        raise AppError("not_found", "Вещь не найдена.", 404)
    return _to_read(item, storage)


@router.delete("/{item_id}", status_code=204, response_class=Response)
async def delete_item(item_id: int, user: CurrentUser, sm: SessionmakerDep) -> Response:
    """Owner withdraws their item (D-23 full cascade, Sprint 6). A DISPUTED live deal blocks
    (423); otherwise live REQUESTED/AGREED/GIVER_CONFIRMED deals auto-cancel (RELEASE, no
    penalty) and the item is deleted. Affected receivers get a deal:cancelled nudge."""
    affected = await deal_service.cascade_delete_item(sm, owner_id=user.id, item_id=item_id)
    for uid in affected:
        await manager.send_to_user(uid, {"type": "deal:cancelled", "item_id": item_id})
    return Response(status_code=204)
