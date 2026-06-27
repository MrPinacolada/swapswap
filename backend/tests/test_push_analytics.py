"""Push abstraction + device tokens (D-30) + analytics no-PD guard (D-34)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User
from app.services import analytics, push_service
from app.services.push import NoopPushProvider, PushPayload, make_push_provider


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


# ───────────────────────────── push payload no-PD (D-30) ─────────────────────────────


def test_push_payload_rejects_pd_fields() -> None:
    # extra="forbid" makes the no-PD boundary structural.
    with pytest.raises(ValidationError):
        PushPayload(event_type="deal:accepted", entity_id=1, name="Аня")  # type: ignore[call-arg]


async def test_noop_provider_records() -> None:
    p = NoopPushProvider()
    await p.send(token="t", platform="fcm", payload=PushPayload(event_type="x", entity_id=1))
    assert len(p.sent) == 1 and p.sent[0][2].entity_id == 1


def test_make_push_provider_default_noop() -> None:
    from app.core.config import get_settings

    assert isinstance(make_push_provider(get_settings()), NoopPushProvider)


# ───────────────────────────── device token register + fanout (D-30) ─────────────────────────────


async def test_register_upserts_one_per_platform(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550001")
    r1 = await api.post(
        "/push/register", json={"device_token": "tok1", "platform": "fcm"}, headers=_auth(uid)
    )
    assert r1.status_code == 204
    r2 = await api.post(
        "/push/register", json={"device_token": "tok2", "platform": "fcm"}, headers=_auth(uid)
    )
    assert r2.status_code == 204
    async with sm() as s:
        rows = (
            await s.execute(
                text("SELECT token FROM device_tokens WHERE user_id = :u"), {"u": uid}
            )
        ).all()
        assert len(rows) == 1 and rows[0][0] == "tok2"  # upserted in place


async def test_register_rejects_bad_platform(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550002")
    r = await api.post(
        "/push/register", json={"device_token": "t", "platform": "telegram"}, headers=_auth(uid)
    )
    assert r.status_code == 422


async def test_notify_fans_out_to_registered_tokens(
    sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550003")
    async with sm() as s, s.begin():
        from app.models.device_token import DeviceToken

        s.add(DeviceToken(user_id=uid, token="tok", platform="fcm"))
    push_service._provider.sent.clear()  # type: ignore[attr-defined]
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=7)
    sent = push_service._provider.sent  # type: ignore[attr-defined]
    assert len(sent) == 1
    token, platform, payload = sent[0]
    assert token == "tok" and platform == "fcm"
    assert payload.event_type == "deal:accepted" and payload.entity_id == 7


# ───────────────────────────── analytics no-PD guard (D-34) ─────────────────────────────


async def test_analytics_emit_rejects_pd(sm: async_sessionmaker[AsyncSession]) -> None:
    async with sm() as s:
        with pytest.raises(ValueError, match="PD keys"):
            analytics.emit(s, "feed_loaded", props={"phone": "+79990000000"})


async def test_analytics_emit_persists(sm: async_sessionmaker[AsyncSession]) -> None:
    async with sm() as s, s.begin():
        analytics.emit(s, "feed_loaded", props={"city": "moscow"})
    async with sm() as s:
        cnt = await s.scalar(
            text("SELECT count(*) FROM analytics_events WHERE event_type='feed_loaded'")
        )
        assert cnt == 1


async def test_swipe_right_emits_analytics(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.category import Category
    from app.models.enums import ItemStatus
    from app.models.item import Item

    uid = await _user(sm, "+79995550010")
    async with sm() as s, s.begin():
        owner = User(phone="+79995550011")
        c = Category(key="FOOTWEAR", name="Обувь", base_price_points=9)
        s.add_all([owner, c])
        await s.flush()
        item = Item(owner_id=owner.id, category_id=c.id, photos=["a.jpg"], title="Туфли",
                    status=ItemStatus.ACTIVE, price_points=10)
        s.add(item)
        await s.flush()
        item_id = item.id
    r = await api.post("/swipes/right", json={"item_id": item_id}, headers=_auth(uid))
    assert r.status_code == 204
    async with sm() as s:
        cnt = await s.scalar(
            text("SELECT count(*) FROM analytics_events WHERE event_type='swipe_right'")
        )
        assert cnt == 1
