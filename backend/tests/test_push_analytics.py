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
        u = User(phone=phone, trans_border_consent=True)  # волна 7 (L7): токен — с согласием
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


async def test_register_moves_token_between_users(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-129: уникален ТОКЕН, а не пара (user, platform).

    Раньше строка первой владелицы оставалась висеть, и на телефон, которым уже пользуется
    другой человек, продолжали приходить уведомления о ЕЁ сделках. Теперь токен переезжает к
    последнему вошедшему — ровно то поведение, которое и нужно."""
    first = await _user(sm, "+79995550001")
    second = await _user(sm, "+79995550021")
    body = {"device_token": "same-device", "platform": "fcm", "app_version": "0.1.1"}
    assert (await api.post("/push/register", json=body, headers=_auth(first))).status_code == 204
    assert (await api.post("/push/register", json=body, headers=_auth(second))).status_code == 204
    async with sm() as s:
        rows = (await s.execute(text("SELECT user_id, app_version FROM device_tokens"))).all()
    assert len(rows) == 1 and rows[0][0] == second and rows[0][1] == "0.1.1"


async def test_register_keeps_two_devices_of_one_user(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Мультидевайс — бесплатный довесок к UNIQUE(token), а не его цель."""
    uid = await _user(sm, "+79995550022")
    for tok, platform in (("phone-tok", "fcm"), ("pad-tok", "ios")):
        r = await api.post(
            "/push/register", json={"device_token": tok, "platform": platform}, headers=_auth(uid)
        )
        assert r.status_code == 204
    async with sm() as s:
        cnt = await s.scalar(
            text("SELECT count(*) FROM device_tokens WHERE user_id = :u"), {"u": uid}
        )
    assert cnt == 2


async def test_unregister_is_idempotent_and_scoped_to_the_owner(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Без `user_id` в WHERE любой авторизованный мог бы снести чужую доставку, зная одно
    значение токена."""
    owner = await _user(sm, "+79995550023")
    stranger = await _user(sm, "+79995550024")
    body = {"device_token": "victim-tok"}
    await api.post("/push/register", json={**body, "platform": "fcm"}, headers=_auth(owner))
    assert (
        await api.request("DELETE", "/push/register", json=body, headers=_auth(stranger))
    ).status_code == 204
    async with sm() as s:
        assert await s.scalar(text("SELECT count(*) FROM device_tokens")) == 1
    assert (
        await api.request("DELETE", "/push/register", json=body, headers=_auth(owner))
    ).status_code == 204
    async with sm() as s:
        assert await s.scalar(text("SELECT count(*) FROM device_tokens")) == 0
    # Удалять нечего — тоже 204.
    assert (
        await api.request("DELETE", "/push/register", json=body, headers=_auth(owner))
    ).status_code == 204


async def test_register_rejects_bad_platform(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550002")
    r = await api.post(
        "/push/register", json={"device_token": "t", "platform": "telegram"}, headers=_auth(uid)
    )
    assert r.status_code == 422


async def test_notify_fans_out_to_registered_tokens(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    uid = await _user(sm, "+79995550003")
    async with sm() as s, s.begin():
        from app.models.device_token import DeviceToken

        u = await s.get(User, uid)
        assert u is not None
        # D-129: доставка гейтится согласием на трансграничную передачу, отдельным от фото-галки.
        u.trans_border_consent = True
        s.add(DeviceToken(user_id=uid, token="tok", platform="fcm"))
    monkeypatch.setattr(get_settings(), "push_provider", "live")
    monkeypatch.setattr(push_service, "is_quiet", lambda *_a, **_kw: False)
    provider = NoopPushProvider()
    push_service.set_test_provider(provider)
    try:
        await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=7)
    finally:
        push_service.set_test_provider(None)
    sent = list(provider.sent)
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
        item = Item(
            owner_id=owner.id,
            category_id=c.id,
            photos=["a.jpg"],
            title="Туфли",
            status=ItemStatus.ACTIVE,
            price_points=10,
        )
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
