"""Event announcements (D-49): admin-only lifecycle, city-scoped visibility, per-user seen-state,
anti-enum detail, idempotent mark-seen, worker auto-end. Backend contract for the future Vue-CRM."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.enums import EventStatus
from app.models.event import Event, EventSeen
from app.models.user import User
from app.services import event_service
from app.ws.manager import manager


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True, city="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, city: str | None = "Москва"
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city=city)
        s.add(u)
        await s.flush()
        return u.id


async def _seed_event(
    sm: async_sessionmaker[AsyncSession],
    *,
    city: str = "Москва",
    status: EventStatus = EventStatus.PUBLISHED,
    starts_in: timedelta = timedelta(days=2),
    duration: timedelta = timedelta(hours=3),
    title: str = "Своп в центре",
) -> int:
    now = datetime.now(UTC)
    starts = now + starts_in
    async with sm() as s, s.begin():
        e = Event(
            title=title,
            city=city,
            address="ул. Пушкина, 1",
            lat=55.75,
            lon=37.61,
            starts_at=starts,
            ends_at=starts + duration,
            status=status,
            published_at=now if status == EventStatus.PUBLISHED else None,
        )
        s.add(e)
        await s.flush()
        return e.id


def _form(**overrides: object) -> dict[str, object]:
    now = datetime.now(UTC)
    base: dict[str, object] = {
        "title": "Своп в Хамовниках",
        "city": "Москва",
        "address": "ул. Льва Толстого, 16",
        "lat": 55.73,
        "lon": 37.59,
        "starts_at": (now + timedelta(days=3)).isoformat(),
        "ends_at": (now + timedelta(days=3, hours=3)).isoformat(),
    }
    base.update(overrides)
    return base


# ---- Admin lifecycle -----------------------------------------------------------------------


async def test_create_is_draft_and_hidden(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000001")
    viewer = await _user(sm, "+79990000002")
    r = await api.post("/admin/events", data=_form(), headers=_auth(mod))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "DRAFT" and body["created_by"] == mod
    event_id = body["id"]
    # DRAFT is invisible to users: not in active, and detail 404s (anti-enum).
    active = await api.get("/events/active", headers=_auth(viewer))
    assert active.status_code == 200 and active.json() == []
    detail = await api.get(f"/events/{event_id}", headers=_auth(viewer))
    assert detail.status_code == 404


async def test_publish_shows_to_same_city_and_second_publish_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000010")
    viewer = await _user(sm, "+79990000011", city="Москва")
    event_id = (await api.post("/admin/events", data=_form(), headers=_auth(mod))).json()["id"]

    pub = await api.post(f"/admin/events/{event_id}/publish", headers=_auth(mod))
    assert pub.status_code == 200 and pub.json()["status"] == "PUBLISHED"
    assert pub.json()["published_at"] is not None

    active = await api.get("/events/active", headers=_auth(viewer))
    assert active.status_code == 200
    cards = active.json()
    assert [c["id"] for c in cards] == [event_id]
    assert cards[0]["seen"] is False

    again = await api.post(f"/admin/events/{event_id}/publish", headers=_auth(mod))
    assert again.status_code == 422 and again.json()["error"] == "already_published"


async def test_publish_already_ended_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000020")
    # A draft whose window is already in the past can't be published.
    draft = await api.post(
        "/admin/events",
        data=_form(
            starts_at=(datetime.now(UTC) - timedelta(hours=4)).isoformat(),
            ends_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        ),
        headers=_auth(mod),
    )
    event_id = draft.json()["id"]
    r = await api.post(f"/admin/events/{event_id}/publish", headers=_auth(mod))
    assert r.status_code == 422 and r.json()["error"] == "event_already_ended"


async def test_create_rejects_bad_dates(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000030")
    now = datetime.now(UTC)
    r = await api.post(
        "/admin/events",
        data=_form(
            starts_at=(now + timedelta(days=2)).isoformat(),
            ends_at=(now + timedelta(days=1)).isoformat(),
        ),
        headers=_auth(mod),
    )
    assert r.status_code == 422 and r.json()["error"] == "invalid_event_dates"


async def test_cancel_removes_from_active_and_nudges_seen(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _moderator(sm, "+79990000040")
    viewer = await _user(sm, "+79990000041", city="Москва")
    event_id = await _seed_event(sm)
    # The viewer has seen it → should get an event:cancelled nudge.
    await api.post(f"/events/{event_id}/seen", headers=_auth(viewer))

    sent: list[tuple[int, dict[str, object]]] = []

    async def _rec(uid: int, msg: dict[str, object]) -> None:
        sent.append((uid, msg))

    monkeypatch.setattr(manager, "send_to_user", _rec)

    r = await api.post(f"/admin/events/{event_id}/cancel", headers=_auth(mod))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert (viewer, {"type": "event:cancelled", "event_id": event_id}) in sent
    # Gone from active immediately.
    active = await api.get("/events/active", headers=_auth(viewer))
    assert active.json() == []


async def test_publish_fanout_reaches_city_user(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _moderator(sm, "+79990000050")
    in_city = await _user(sm, "+79990000051", city="Москва")
    other_city = await _user(sm, "+79990000052", city="Казань")
    event_id = (await api.post("/admin/events", data=_form(), headers=_auth(mod))).json()["id"]

    sent: list[int] = []

    async def _rec(uid: int, msg: dict[str, object]) -> None:
        if msg.get("type") == "event:published":
            sent.append(uid)

    monkeypatch.setattr(manager, "send_to_user", _rec)
    await api.post(f"/admin/events/{event_id}/publish", headers=_auth(mod))
    assert in_city in sent and other_city not in sent


async def test_delete_draft_ok_published_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79990000060")
    draft_id = (await api.post("/admin/events", data=_form(), headers=_auth(mod))).json()["id"]
    ok = await api.delete(f"/admin/events/{draft_id}", headers=_auth(mod))
    assert ok.status_code == 204

    published_id = await _seed_event(sm)
    blocked = await api.delete(f"/admin/events/{published_id}", headers=_auth(mod))
    assert blocked.status_code == 422 and blocked.json()["error"] == "use_cancel_instead"


async def test_non_moderator_forbidden(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79990000070")
    assert (await api.get("/admin/events", headers=_auth(plain))).status_code == 403
    assert (await api.post("/admin/events", data=_form(), headers=_auth(plain))).status_code == 403


# ---- User-facing visibility ----------------------------------------------------------------


async def test_city_scope_isolates(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    spb_viewer = await _user(sm, "+79990000080", city="Санкт-Петербург")
    await _seed_event(sm, city="Москва")
    r = await api.get("/events/active", headers=_auth(spb_viewer))
    assert r.status_code == 200 and r.json() == []


async def test_no_city_returns_empty(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    nomad = await _user(sm, "+79990000090", city=None)
    await _seed_event(sm, city="Москва")
    r = await api.get("/events/active", headers=_auth(nomad))
    assert r.status_code == 200 and r.json() == []


async def test_active_sorted_by_starts_at_all_unseen(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990000100", city="Москва")
    later = await _seed_event(sm, starts_in=timedelta(days=5), title="Поздний")
    sooner = await _seed_event(sm, starts_in=timedelta(days=1), title="Скорый")
    r = await api.get("/events/active", headers=_auth(viewer))
    cards = r.json()
    assert [c["id"] for c in cards] == [sooner, later]  # nearest first
    assert all(c["seen"] is False for c in cards)


async def test_seen_idempotent_and_flips_flag(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990000110", city="Москва")
    event_id = await _seed_event(sm)
    first = await api.post(f"/events/{event_id}/seen", headers=_auth(viewer))
    assert first.status_code == 204

    async with sm() as s:
        seen_at_1 = await s.scalar(
            select(EventSeen.seen_at).where(
                EventSeen.user_id == viewer, EventSeen.event_id == event_id
            )
        )
    second = await api.post(f"/events/{event_id}/seen", headers=_auth(viewer))
    assert second.status_code == 204
    async with sm() as s:
        count = await s.scalar(
            select(func.count()).select_from(EventSeen).where(EventSeen.event_id == event_id)
        )
        seen_at_2 = await s.scalar(
            select(EventSeen.seen_at).where(
                EventSeen.user_id == viewer, EventSeen.event_id == event_id
            )
        )
    assert count == 1 and seen_at_1 == seen_at_2  # one row, timestamp untouched
    # active now reports seen=true.
    active = await api.get("/events/active", headers=_auth(viewer))
    assert active.json()[0]["seen"] is True


async def test_seen_on_hidden_event_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990000120", city="Москва")
    draft = await _seed_event(sm, status=EventStatus.DRAFT)
    r = await api.post(f"/events/{draft}/seen", headers=_auth(viewer))
    assert r.status_code == 404


async def test_detail_visible_for_ended_hidden_for_cancelled(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990000130", city="Москва")
    ended = await _seed_event(sm, status=EventStatus.ENDED)
    cancelled = await _seed_event(sm, status=EventStatus.CANCELLED)
    assert (await api.get(f"/events/{ended}", headers=_auth(viewer))).status_code == 200
    assert (await api.get(f"/events/{cancelled}", headers=_auth(viewer))).status_code == 404


# ---- Edit + worker -------------------------------------------------------------------------


async def test_material_edit_keeps_seen_and_nudges(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _moderator(sm, "+79990000140")
    viewer = await _user(sm, "+79990000141", city="Москва")
    event_id = await _seed_event(sm)
    await api.post(f"/events/{event_id}/seen", headers=_auth(viewer))

    sent: list[tuple[int, dict[str, object]]] = []

    async def _rec(uid: int, msg: dict[str, object]) -> None:
        sent.append((uid, msg))

    monkeypatch.setattr(manager, "send_to_user", _rec)
    # Still before the seeded ends_at (~2d 3h out); moving starts_at is a material change.
    new_start = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await api.patch(
        f"/admin/events/{event_id}",
        data={"address": "Новый адрес, 5", "starts_at": new_start},
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["address"] == "Новый адрес, 5"
    assert (viewer, {"type": "event:updated", "event_id": event_id}) in sent
    # seen-state survives the edit (no repeat full-screen).
    async with sm() as s:
        still_seen = await s.scalar(
            select(func.count()).select_from(EventSeen).where(EventSeen.event_id == event_id)
        )
    assert still_seen == 1


async def test_worker_sweep_ends_due_events(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _user(sm, "+79990000150", city="Москва")
    # Published but already past its window.
    past = await _seed_event(sm, starts_in=timedelta(hours=-4), duration=timedelta(hours=1))
    async with sm() as s, s.begin():
        s.add(EventSeen(user_id=viewer, event_id=past))

    async with sm() as s, s.begin():
        ended = await event_service.sweep_ended(s)

    assert ended and ended[0][0] == past and viewer in ended[0][1]
    async with sm() as s:
        row = await s.get(Event, past)
        assert row is not None and row.status == EventStatus.ENDED
    # Gone from active (double-filter would already hide it, worker cleaned the status too).
    active = await api.get("/events/active", headers=_auth(viewer))
    assert active.json() == []
