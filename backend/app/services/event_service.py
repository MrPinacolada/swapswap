"""Event announcement logic (D-49). Thin routers call these; the router commits (reads don't).

Status transitions (publish/cancel/update) take a row lock (`SELECT ... FOR UPDATE`) so two
concurrent CRM tabs serialize — the loser sees the already-moved status and gets a clean 422,
never a 500 or a lost update. `mark_seen` is idempotent (ON CONFLICT DO NOTHING). Visibility is
anti-enum: a hidden id (DRAFT/CANCELLED) 404s exactly like a nonexistent one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import EventStatus
from app.models.event import Event, EventSeen
from app.models.user import User
from app.services import analytics

# Editable only before it is terminal.
_EDITABLE = (EventStatus.DRAFT, EventStatus.PUBLISHED)
# Publicly reachable (detail screen / mark-seen). DRAFT/CANCELLED → 404 (anti-enum).
_VISIBLE = (EventStatus.PUBLISHED, EventStatus.ENDED)
# Changing one of these on a PUBLISHED event materially affects someone who already saw it →
# a soft WS nudge to seen-holders (never a repeat full-screen). Cosmetic edits stay silent.
_MATERIAL_FIELDS = frozenset({"starts_at", "ends_at", "address", "lat", "lon"})


def _validate_dates(starts_at: datetime, ends_at: datetime) -> None:
    if starts_at >= ends_at:
        raise AppError("invalid_event_dates", "Начало должно быть раньше конца.", 422)


async def _locked(session: AsyncSession, event_id: int) -> Event:
    event = (
        await session.execute(select(Event).where(Event.id == event_id).with_for_update())
    ).scalar_one_or_none()
    if event is None:
        raise AppError("not_found", "Событие не найдено.", 404)
    return event


# ---- Admin (CRM) --------------------------------------------------------------------------


async def create_event(
    session: AsyncSession,
    *,
    creator_id: int,
    title: str,
    description: str | None,
    city: str,
    address: str,
    lat: float,
    lon: float,
    starts_at: datetime,
    ends_at: datetime,
    cover_image: str | None = None,
) -> Event:
    _validate_dates(starts_at, ends_at)
    event = Event(
        title=title,
        description=description,
        city=city,
        address=address,
        lat=lat,
        lon=lon,
        starts_at=starts_at,
        ends_at=ends_at,
        cover_image=cover_image,
        created_by=creator_id,
        status=EventStatus.DRAFT,
    )
    session.add(event)
    await session.flush()  # populate event.id for the response
    return event


async def update_event(
    session: AsyncSession, *, event_id: int, fields: dict[str, Any]
) -> tuple[Event, bool]:
    """Patch a DRAFT/PUBLISHED event. `fields` carries only provided (non-None) values. Returns
    (event, material_change) — material_change is True when a PUBLISHED event's time/place moved,
    so the router can nudge users who already saw it. seen-state is NEVER reset by an edit."""
    event = await _locked(session, event_id)
    if event.status not in _EDITABLE:
        raise AppError(
            "event_locked", "Событие завершено или отменено — редактировать нельзя.", 422
        )
    provided = {k: v for k, v in fields.items() if v is not None}
    # QS-L15 (B-65): city targets the audience (list_active_for_user filters Event.city==user.city).
    # Changing it on a PUBLISHED event silently drops it from the old city's feed + re-homes it with
    # no reconciliation for seen-holders. Lock it once published — move = cancel + recreate.
    if (
        event.status == EventStatus.PUBLISHED
        and "city" in provided
        and provided["city"] != event.city
    ):
        raise AppError(
            "event_city_locked",
            "Город опубликованного события менять нельзя — отмени и создай заново.",
            422,
        )
    new_starts = provided.get("starts_at", event.starts_at)
    new_ends = provided.get("ends_at", event.ends_at)
    _validate_dates(new_starts, new_ends)
    material = False
    for key, value in provided.items():
        if (
            event.status == EventStatus.PUBLISHED
            and key in _MATERIAL_FIELDS
            and getattr(event, key) != value
        ):
            material = True
        setattr(event, key, value)
    return event, material


async def publish_event(session: AsyncSession, *, event_id: int) -> Event:
    """DRAFT → PUBLISHED (CAS via row lock). Idempotent-safe: a second publish 422s, not 500s."""
    event = await _locked(session, event_id)
    if event.status == EventStatus.PUBLISHED:
        raise AppError("already_published", "Событие уже опубликовано.", 422)
    if event.status != EventStatus.DRAFT:
        raise AppError("event_locked", "Опубликовать можно только черновик.", 422)
    now = datetime.now(UTC)
    if event.ends_at <= now:
        raise AppError("event_already_ended", "Событие уже прошло — публиковать нечего.", 422)
    event.status = EventStatus.PUBLISHED
    event.published_at = now
    return event


async def cancel_event(session: AsyncSession, *, event_id: int) -> tuple[Event, list[int]]:
    """DRAFT/PUBLISHED → CANCELLED (terminal). Returns the user ids who already saw it, so the
    router fans out event:cancelled and their open banner/detail disappears without a poll."""
    event = await _locked(session, event_id)
    if event.status not in _EDITABLE:
        raise AppError("event_locked", "Событие уже завершено или отменено.", 422)
    event.status = EventStatus.CANCELLED
    event.cancelled_at = datetime.now(UTC)
    seen_ids = await seen_user_ids(session, event_id=event_id)
    return event, seen_ids


async def delete_event(session: AsyncSession, *, event_id: int) -> None:
    """Hard-delete — only a DRAFT (nobody has seen it). A visible event is withdrawn via cancel,
    preserving history + EventSeen consistency."""
    event = await session.get(Event, event_id)
    if event is None:
        raise AppError("not_found", "Событие не найдено.", 404)
    if event.status != EventStatus.DRAFT:
        raise AppError(
            "use_cancel_instead", "Опубликованное событие нельзя удалить — отмени его.", 422
        )
    await session.delete(event)


async def list_admin_events(
    session: AsyncSession, *, status: EventStatus | None, limit: int, offset: int
) -> list[Event]:
    stmt = select(Event)
    if status is not None:
        stmt = stmt.where(Event.status == status)
    stmt = stmt.order_by(Event.id.desc()).limit(limit).offset(offset)
    return list((await session.scalars(stmt)).all())


async def get_admin_event(session: AsyncSession, *, event_id: int) -> Event:
    event = await session.get(Event, event_id)
    if event is None:
        raise AppError("not_found", "Событие не найдено.", 404)
    return event


async def city_user_ids(session: AsyncSession, *, city: str) -> list[int]:
    """Live users of a city — the best-effort audience for an event:published nudge."""
    stmt = select(User.id).where(User.city == city, User.deleted_at.is_(None))
    return list((await session.scalars(stmt)).all())


async def seen_user_ids(session: AsyncSession, *, event_id: int) -> list[int]:
    """User ids who already saw this event — the targeted audience for cancel/end/material-edit
    nudges (so their open banner/detail reconciles without waiting for a poll)."""
    stmt = select(EventSeen.user_id).where(EventSeen.event_id == event_id)
    return list((await session.scalars(stmt)).all())


# ---- User-facing --------------------------------------------------------------------------


async def list_active_for_user(session: AsyncSession, *, user: User) -> list[tuple[Event, bool]]:
    """PUBLISHED events in the user's city, not yet ended, nearest first, each with the per-user
    `seen` flag. The (status, ends_at) filter is independent of the worker (no leaked past event).
    No city → []."""
    if user.city is None:
        return []
    seen_clause = exists().where((EventSeen.user_id == user.id) & (EventSeen.event_id == Event.id))
    stmt = (
        select(Event, seen_clause.label("seen"))
        .where(
            Event.status == EventStatus.PUBLISHED,
            Event.city == user.city,
            Event.ends_at > func.now(),
        )
        .order_by(Event.starts_at.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [(row[0], bool(row[1])) for row in rows]


async def get_event_detail(session: AsyncSession, *, event_id: int) -> Event:
    event = await session.get(Event, event_id)
    if event is None or event.status not in _VISIBLE:
        raise AppError("not_found", "Событие не найдено.", 404)
    return event


async def mark_seen(session: AsyncSession, *, user_id: int, event_id: int) -> None:
    """Idempotent: repeat calls don't move seen_at (ON CONFLICT DO NOTHING). Only for a visible
    event; a hidden/nonexistent id 404s (anti-enum)."""
    event = await session.get(Event, event_id)
    if event is None or event.status not in _VISIBLE:
        raise AppError("not_found", "Событие не найдено.", 404)
    stmt = (
        pg_insert(EventSeen)
        .values(user_id=user_id, event_id=event_id)
        .on_conflict_do_nothing(index_elements=["user_id", "event_id"])
        .returning(EventSeen.event_id)
    )
    inserted = await session.scalar(stmt)
    if inserted is not None:
        # D-60: первый показ анонса этому юзеру (reach офлайн-эвента). Повторы не считаются.
        analytics.emit(session, "event_seen", props={"event_id": event_id})


# ---- Worker -------------------------------------------------------------------------------


async def sweep_ended(session: AsyncSession) -> list[tuple[int, list[int]]]:
    """Set-based, idempotent (the predicate excludes already-ENDED rows). Flips PUBLISHED events
    past ends_at to ENDED and returns (event_id, seen_user_ids) so the worker can fan out
    event:ended to open sessions. Caller commits."""
    result = await session.execute(
        update(Event)
        .where(Event.status == EventStatus.PUBLISHED, Event.ends_at <= func.now())
        .values(status=EventStatus.ENDED)
        .returning(Event.id)
    )
    ended_ids = [row[0] for row in result.all()]
    out: list[tuple[int, list[int]]] = []
    for eid in ended_ids:
        out.append((eid, await seen_user_ids(session, event_id=eid)))
    return out
