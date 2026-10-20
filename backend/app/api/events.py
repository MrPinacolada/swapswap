"""Event announcements (D-49). Two routers:

- `router` (/events) — user-facing: the active list (with per-user `seen`), detail, mark-seen.
- `admin_router` (/admin/events) — moderator CRM surface (ModeratorUser); the NEXT task's Vue-CRM
  consumes these. Thin — lifecycle + validation live in event_service.

WS nudges are best-effort (the worker holds no sockets; publish/cancel run in the web process
and fan out via the Valkey channel). Clients treat every nudge as «refetch active», so a missed
frame self-heals on the next foreground poll.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile

from app.api.deps import CurrentUser, ModeratorUser, SessionDep, SessionmakerDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.enums import EventStatus
from app.models.event import Event
from app.schemas.event import (
    EVENT_ADDRESS_MAX,
    EVENT_DESCRIPTION_MAX,
    EVENT_TITLE_MAX,
    EventAdminRead,
    EventCard,
    EventDetail,
)
from app.services import event_service, push_service
from app.services.images import process_image_async
from app.services.storage import StorageProvider, storage_key
from app.ws.manager import manager

router = APIRouter(prefix="/events", tags=["events"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])
_settings = get_settings()

_CITY_MAX = 80


def _as_utc(dt: datetime) -> datetime:
    """Normalize a Form-parsed datetime to tz-aware UTC (naive → assume UTC) so it compares
    cleanly with datetime.now(UTC) and the tz-aware DB columns."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _required(value: str, *, code: str, max_len: int, label: str) -> str:
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= max_len:
        raise AppError(f"invalid_{code}", f"{label}: от 1 до {max_len} символов.", 422)
    return cleaned


def _optional_description(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if len(cleaned) > EVENT_DESCRIPTION_MAX:
        raise AppError(
            "description_too_long", f"Описание: до {EVENT_DESCRIPTION_MAX} символов.", 422
        )
    return cleaned or None


async def _store_cover(cover: UploadFile, storage: StorageProvider) -> str:
    """EXIF-strip + resize + upload the cover (same pipeline as item photos). Returns the S3 key."""
    raw = await cover.read()
    if len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Обложка слишком большая. Попробуй другое фото.", 422)
    data, content_type, ext = await process_image_async(raw, _settings.image_max_dimension)
    key = storage_key(ext, prefix="events")
    await storage.put(key, data, content_type)
    return key


def _cover_url(event: Event, storage: StorageProvider) -> str | None:
    return storage.url(event.cover_image) if event.cover_image else None


def _admin_read(event: Event, storage: StorageProvider) -> EventAdminRead:
    return EventAdminRead(
        id=event.id,
        title=event.title,
        description=event.description,
        city=event.city,
        address=event.address,
        lat=event.lat,
        lon=event.lon,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        cover_image_url=_cover_url(event, storage),
        status=event.status,
        published_at=event.published_at,
        cancelled_at=event.cancelled_at,
        created_by=event.created_by,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


# ---- User-facing ---------------------------------------------------------------------------


@router.get("/active", response_model=list[EventCard])
async def active_events(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[EventCard]:
    """PUBLISHED events in the user's city, not yet ended, nearest first, each with the per-user
    `seen` flag (server-side truth for overlay-vs-banner). No city → []."""
    pairs = await event_service.list_active_for_user(session, user=user)
    return [
        EventCard(
            id=event.id,
            title=event.title,
            cover_image_url=_cover_url(event, storage),
            city=event.city,
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            seen=seen,
            address=event.address,
        )
        for event, seen in pairs
    ]


@router.get("/{event_id}", response_model=EventDetail)
async def event_detail(
    event_id: int, _user: CurrentUser, session: SessionDep, storage: StorageDep
) -> EventDetail:
    """Public venue detail. PUBLISHED/ENDED only; DRAFT/CANCELLED/unknown → 404 (anti-enum)."""
    event = await event_service.get_event_detail(session, event_id=event_id)
    return EventDetail(
        id=event.id,
        title=event.title,
        description=event.description,
        city=event.city,
        address=event.address,
        lat=event.lat,
        lon=event.lon,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        cover_image_url=_cover_url(event, storage),
        status=event.status,
    )


@router.post("/{event_id}/seen", status_code=204, response_class=Response)
async def mark_event_seen(event_id: int, user: CurrentUser, session: SessionDep) -> Response:
    """Idempotent: the full-screen overlay shows exactly once per event; every dismissal path
    calls this, and from then on the banner is the only re-surface."""
    await event_service.mark_seen(session, user_id=user.id, event_id=event_id)
    await session.commit()
    return Response(status_code=204)


# ---- Admin (CRM) ---------------------------------------------------------------------------


@admin_router.post("/events", response_model=EventAdminRead, status_code=201)
async def create_event(
    _mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    title: Annotated[str, Form()],
    city: Annotated[str, Form()],
    address: Annotated[str, Form()],
    lat: Annotated[float, Form()],
    lon: Annotated[float, Form()],
    starts_at: Annotated[datetime, Form()],
    ends_at: Annotated[datetime, Form()],
    description: Annotated[str | None, Form()] = None,
    cover: Annotated[UploadFile | None, File()] = None,
) -> EventAdminRead:
    """Create a DRAFT. `city` must match the onboarding canonical set (D-17) — a typo reaches
    no one. cover is optional (client falls back to a template overlay)."""
    cover_key = await _store_cover(cover, storage) if cover is not None else None
    event = await event_service.create_event(
        session,
        creator_id=_mod.id,
        title=_required(title, code="title", max_len=EVENT_TITLE_MAX, label="Название"),
        description=_optional_description(description),
        city=_required(city, code="city", max_len=_CITY_MAX, label="Город"),
        address=_required(address, code="address", max_len=EVENT_ADDRESS_MAX, label="Адрес"),
        lat=lat,
        lon=lon,
        starts_at=_as_utc(starts_at),
        ends_at=_as_utc(ends_at),
        cover_image=cover_key,
    )
    await session.commit()
    return _admin_read(event, storage)


@admin_router.patch("/events/{event_id}", response_model=EventAdminRead)
async def patch_event(
    event_id: int,
    _mod: ModeratorUser,
    session: SessionDep,
    sm: SessionmakerDep,
    storage: StorageDep,
    title: Annotated[str | None, Form()] = None,
    city: Annotated[str | None, Form()] = None,
    address: Annotated[str | None, Form()] = None,
    lat: Annotated[float | None, Form()] = None,
    lon: Annotated[float | None, Form()] = None,
    starts_at: Annotated[datetime | None, Form()] = None,
    ends_at: Annotated[datetime | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    cover: Annotated[UploadFile | None, File()] = None,
) -> EventAdminRead:
    """Edit a DRAFT/PUBLISHED event (terminal → 422). seen-state is never reset. A material change
    (time/place) on a PUBLISHED event nudges everyone who already saw it (event:updated → refetch);
    cosmetic edits stay silent. Only provided (non-None) fields change."""
    cover_key = await _store_cover(cover, storage) if cover is not None else None
    fields: dict[str, object] = {
        "title": _required(title, code="title", max_len=EVENT_TITLE_MAX, label="Название")
        if title is not None
        else None,
        "description": _optional_description(description),
        "city": _required(city, code="city", max_len=_CITY_MAX, label="Город")
        if city is not None
        else None,
        "address": _required(address, code="address", max_len=EVENT_ADDRESS_MAX, label="Адрес")
        if address is not None
        else None,
        "lat": lat,
        "lon": lon,
        "starts_at": _as_utc(starts_at) if starts_at is not None else None,
        "ends_at": _as_utc(ends_at) if ends_at is not None else None,
        "cover_image": cover_key,
    }
    event, material = await event_service.update_event(session, event_id=event_id, fields=fields)
    await session.commit()
    await session.refresh(event)  # updated_at is a server onupdate → reload before serializing
    if material:
        seen_ids = await event_service.seen_user_ids(session, event_id=event_id)
        for uid in seen_ids:
            await manager.send_to_user(uid, {"type": "event:updated", "event_id": event_id})
        # Это СЕРВИСНОЕ уведомление, а не реклама: адрес или время поменялись у того, кто уже
        # отреагировал на анонс и, возможно, собрался ехать. `event:published` (то есть сам
        # анонс) — категория «Подборки» и в релиз 1 не входит.
        await push_service.notify(
            sm,
            user_ids=list(seen_ids),
            event_type="event:updated",
            entity_id=event_id,
            # Дискриминатор обязателен: анонс правят не один раз (сначала адрес, через час
            # время), а идемпотентность держит ключ сутки — без него вторая правка молча не
            # доехала бы ни до кого. `updated_at` меняется на каждой материальной правке.
            dedup=event.updated_at.isoformat(),
        )
    return _admin_read(event, storage)


@admin_router.post("/events/{event_id}/publish", response_model=EventAdminRead)
async def publish_event(
    event_id: int, _mod: ModeratorUser, session: SessionDep, storage: StorageDep
) -> EventAdminRead:
    """DRAFT → PUBLISHED. Best-effort event:published to online users of the event's city."""
    event = await event_service.publish_event(session, event_id=event_id)
    await session.commit()
    await session.refresh(event)  # updated_at is a server onupdate → reload before serializing
    for uid in await event_service.city_user_ids(session, city=event.city):
        await manager.send_to_user(uid, {"type": "event:published", "event_id": event.id})
    return _admin_read(event, storage)


@admin_router.post("/events/{event_id}/cancel", response_model=EventAdminRead)
async def cancel_event(
    event_id: int,
    _mod: ModeratorUser,
    session: SessionDep,
    sm: SessionmakerDep,
    storage: StorageDep,
) -> EventAdminRead:
    """DRAFT/PUBLISHED → CANCELLED. event:cancelled to everyone who already saw it so their open
    banner/detail clears without a poll."""
    event, seen_ids = await event_service.cancel_event(session, event_id=event_id)
    await session.commit()
    await session.refresh(event)  # updated_at is a server onupdate → reload before serializing
    for uid in seen_ids:
        await manager.send_to_user(uid, {"type": "event:cancelled", "event_id": event.id})
    await push_service.notify(
        sm, user_ids=list(seen_ids), event_type="event:cancelled", entity_id=event.id
    )
    return _admin_read(event, storage)


@admin_router.delete("/events/{event_id}", status_code=204, response_class=Response)
async def delete_event(event_id: int, _mod: ModeratorUser, session: SessionDep) -> Response:
    """Hard-delete a DRAFT only (nobody saw it). A visible event must be cancelled → 422."""
    await event_service.delete_event(session, event_id=event_id)
    await session.commit()
    return Response(status_code=204)


@admin_router.get("/events", response_model=list[EventAdminRead])
async def list_events(
    _mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    status: EventStatus | None = None,
    page: int = 1,
    limit: int = 20,
) -> list[EventAdminRead]:
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    events = await event_service.list_admin_events(
        session, status=status, limit=limit, offset=offset
    )
    return [_admin_read(event, storage) for event in events]


@admin_router.get("/events/{event_id}", response_model=EventAdminRead)
async def get_event(
    event_id: int, _mod: ModeratorUser, session: SessionDep, storage: StorageDep
) -> EventAdminRead:
    event = await event_service.get_admin_event(session, event_id=event_id)
    return _admin_read(event, storage)
