"""Retention workers (D-32) + account deletion (D-33) + lifecycle anchors + consent survival."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import BgStatus, DealStatus, ItemStatus, WardrobeSourceType
from app.models.item import Item
from app.models.user import User
from app.models.user_consent import UserConsent
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider
from app.workers import retention
from app.workers.moderation import sweep_stuck_wardrobe_bg


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="moscow")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


# ───────────────────────────── lifecycle anchors (D-32) ─────────────────────────────


async def test_lifecycle_stamps_activated_and_terminal(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid = await _user(sm, "+79993330001")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=uid, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        assert item is not None and item.activated_at is None and item.terminal_at is None
        item.status = ItemStatus.ACTIVE
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.activated_at is not None  # first activation stamped
        first_activated = item.activated_at
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        item.status = ItemStatus.REJECTED
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.terminal_at is not None
        assert item.activated_at == first_activated  # not reset
    # Resubmit (REJECTED → PENDING) clears terminal_at so it isn't purged.
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        item.status = ItemStatus.PENDING
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.terminal_at is None


async def test_lifecycle_stamps_deal_cancelled(sm: async_sessionmaker[AsyncSession]) -> None:
    g = await _user(sm, "+79993330010")
    r = await _user(sm, "+79993330011")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        deal = Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.REQUESTED)
        s.add(deal)
    async with sm() as s, s.begin():
        deal = await s.get(Deal, deal.id)
        assert deal is not None and deal.cancelled_at is None
        deal.status = DealStatus.CANCELLED
    async with sm() as s:
        deal = await s.get(Deal, deal.id)
        assert deal is not None and deal.cancelled_at is not None


# ───────────────────────────── photo purge (D-32) ─────────────────────────────


async def test_photo_purge_window_and_idempotent(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993330020")
    cid = await _category(sm)
    await mem_storage.put("items/old.jpg", b"x", "image/jpeg")
    await mem_storage.put("items/recent.jpg", b"y", "image/jpeg")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        old = Item(owner_id=uid, category_id=cid, photos=["items/old.jpg"], title="old",
                   status=ItemStatus.HANDED_OVER)
        recent = Item(owner_id=uid, category_id=cid, photos=["items/recent.jpg"], title="new",
                      status=ItemStatus.REJECTED)
        s.add_all([old, recent])
        await s.flush()
        old.terminal_at = now - timedelta(days=8)  # past the 7d window
        recent.terminal_at = now - timedelta(days=2)  # still inside
    n = await retention.purge_item_photos(sm, mem_storage, days=7, batch=50)
    assert n == 1
    async with sm() as s:
        assert (await s.get(Item, old.id)).photos == []
        assert (await s.get(Item, recent.id)).photos == ["items/recent.jpg"]
    assert "items/old.jpg" not in mem_storage.store
    assert await retention.purge_item_photos(sm, mem_storage, days=7, batch=50) == 0  # idempotent


# ───────────────────────────── chat purge (D-32) ─────────────────────────────


async def test_chat_purge_window_and_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    g = await _user(sm, "+79993330030")
    r = await _user(sm, "+79993330031")
    cid = await _category(sm)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        old = Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.COMPLETED,
                   receiver_confirmed_at=now - timedelta(days=91))
        s.add(old)
        await s.flush()
        s.add(ChatMessage(deal_id=old.id, sender_id=g, text="привет"))
    storage = MemoryStorageProvider()
    n = await retention.purge_chats(sm, storage, days=90, hard_max_days=365, batch=100)
    assert n == 1
    # idempotent (no messages left)
    assert await retention.purge_chats(sm, storage, days=90, hard_max_days=365, batch=100) == 0


# ───────────────────────────── phone pseudonymization (D-32) ─────────────────────────────


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        phone_hash_salt="test-salt",
        phone_pseudonymize_days=30,
        phone_hash_ttl_days=365,
    )


async def test_phone_pseudonymize_window_and_profile_null(
    sm: async_sessionmaker[AsyncSession]
) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        u = User(phone="+79993330040", name="Аня", avatar_url="http://a", city="moscow",
                 deleted_at=now - timedelta(days=31))
        s.add(u)
        await s.flush()
        s.add(DeviceToken(user_id=u.id, token="tok", platform="fcm"))
        uid = u.id
    n = await retention.pseudonymize_phones(sm, settings=_settings())
    assert n == 1
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.phone.startswith("pseudo:") and u.name is None and u.city is None
        # Device tokens of a deleted account are dropped.
        assert await s.scalar(text("SELECT count(*) FROM device_tokens")) == 0
    # Fresh deletion (29d) is NOT pseudonymized.
    async with sm() as s, s.begin():
        s.add(User(phone="+79993330041", deleted_at=now - timedelta(days=29)))
    await retention.pseudonymize_phones(sm, settings=_settings())
    async with sm() as s:
        fresh = await s.scalar(text("SELECT phone FROM users WHERE phone = '+79993330041'"))
        assert fresh == "+79993330041"  # untouched


async def test_phone_hash_purged_after_ttl(sm: async_sessionmaker[AsyncSession]) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        u = User(phone="pseudo:" + "a" * 64, deleted_at=now - timedelta(days=400))
        s.add(u)
        await s.flush()
        uid = u.id
    await retention.pseudonymize_phones(sm, settings=_settings())
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.phone == f"purged:{uid}"


# ───────────────────────────── account deletion (D-33) ─────────────────────────────


async def test_delete_account_blocks_auth_and_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330050")
    r = await api.delete("/users/me", headers=_auth(uid))
    assert r.status_code == 204
    # Auth blocked everywhere after deletion.
    assert (await api.get("/users/me", headers=_auth(uid))).status_code == 403
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.deleted_at is not None and u.name is None


async def test_delete_account_purges_item_geo(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """M2 (security-audit / D-43): deleting an account nulls the private pickup point on the user's
    pinned items immediately (not only whenever the retention purge_precise_geo eventually fires),
    so the true home-area coordinate never lingers."""
    uid = await _user(sm, "+79993330070")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=uid, category_id=cid, photos=["a.jpg"], title="x",
                    status=ItemStatus.ACTIVE, geo_pinned=True, lat=55.76, lon=37.62)
        s.add(item)
        await s.flush()
        iid = item.id
    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        it = await s.get(Item, iid)
        assert it is not None and it.geo_pinned is False and it.lat is None and it.lon is None


async def test_delete_account_closes_open_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """BA-gap fix: deleting an account retires its still-open items (→ REJECTED) so a deleted
    account's giveaways leave the feed and can't spawn a deal with an absent giver. An already
    terminal item (HANDED_OVER) is left untouched."""
    uid = await _user(sm, "+79993330080")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        active = Item(owner_id=uid, category_id=cid, photos=["a.jpg"], title="x",
                      status=ItemStatus.ACTIVE)
        done = Item(owner_id=uid, category_id=cid, photos=["b.jpg"], title="y",
                    status=ItemStatus.HANDED_OVER)
        s.add_all([active, done])
        await s.flush()
        aid, did = active.id, done.id
    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        a = await s.get(Item, aid)
        d = await s.get(Item, did)
        assert a is not None and a.status == ItemStatus.REJECTED  # open item retired
        assert d is not None and d.status == ItemStatus.HANDED_OVER  # terminal stays as-is


async def test_delete_account_blocked_by_live_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    g = await _user(sm, "+79993330060")
    r = await _user(sm, "+79993330061")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x",
                    status=ItemStatus.RESERVED)
        s.add(item)
        await s.flush()
        s.add(Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.AGREED))
    resp = await api.delete("/users/me", headers=_auth(g))
    assert resp.status_code == 409 and resp.json()["error"] == "active_deal_exists"


async def test_consent_survives_physical_user_deletion(
    sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330070")
    async with sm() as s, s.begin():
        s.add(UserConsent(user_id=uid, consent_version="1.0", phone_pd=True, geo_pd=True,
                          trans_border=True, age18=True, tos=True))
    # Physical delete of the user → SET NULL keeps the consent audit row (D-33).
    async with sm() as s, s.begin():
        await s.execute(text("DELETE FROM users WHERE id = :i"), {"i": uid})
    async with sm() as s:
        row = await s.scalar(text("SELECT user_id FROM user_consents WHERE consent_version='1.0'"))
        cnt = await s.scalar(text("SELECT count(*) FROM user_consents"))
        assert cnt == 1 and row is None  # survives, user_id nulled


async def test_chat_purge_admin_giver_dispute(sm: async_sessionmaker[AsyncSession]) -> None:
    """QS-H3 (B-65): a dispute resolved for the GIVER (admin_resolve outcome=giver) → COMPLETED with
    BOTH receiver_confirmed_at AND cancelled_at NULL. purge_chats must still delete its (mod-
    read, most sensitive) transcript — anchored on disputed_at. Previously it was never purged."""
    g = await _user(sm, "+79993330090")
    r = await _user(sm, "+79993330091")
    cid = await _category(sm)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        deal = Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.COMPLETED)
        s.add(deal)
        await s.flush()
        deal.disputed_at = now - timedelta(days=91)  # disputed + resolved long ago
        assert deal.receiver_confirmed_at is None and deal.cancelled_at is None  # the H3 shape
        s.add(ChatMessage(deal_id=deal.id, sender_id=g, text="спор о передаче"))
    n = await retention.purge_chats(
        sm, MemoryStorageProvider(), days=90, hard_max_days=365, batch=100
    )
    assert n == 1  # purged via the disputed_at fallback anchor (was 0 before the fix)


@pytest.mark.asyncio
async def test_purge_orphan_tryon_src() -> None:
    """Ревью-неблокер (tester MEDIUM-2): tryon-src старше N часов — сирота (цепочка живёт
    минуты) → удаляется; свежие и чужие префиксы не трогаются."""
    storage = MemoryStorageProvider()
    await storage.put("tryon-src/old.jpg", b"x", "image/jpeg")
    await storage.put("tryon-src/fresh.jpg", b"y", "image/jpeg")
    await storage.put("tryon/result.png", b"z", "image/png")  # не под префиксом — не трогаем
    storage.put_at["tryon-src/old.jpg"] = datetime.now(UTC) - timedelta(hours=25)
    purged = await retention.purge_orphan_tryon_src(storage, hours=24)
    assert purged == 1
    assert "tryon-src/old.jpg" not in storage.store
    assert "tryon-src/fresh.jpg" in storage.store
    assert "tryon/result.png" in storage.store


@pytest.mark.asyncio
async def test_sweep_stuck_wardrobe_bg(sm: async_sessionmaker[AsyncSession]) -> None:
    """Ревью-неблокер (tester LOW-1): PENDING без живой bg-джобы старше N минут → FAILED
    (у юзера появляется «Повторить»); свежий PENDING не трогается."""
    uid = await _user(sm, "+79993330092")
    async with sm() as s, s.begin():
        stuck = WardrobeItem(
            user_id=uid, source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/stuck.jpg", bg_status=BgStatus.PENDING,
        )
        fresh = WardrobeItem(
            user_id=uid, source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/fresh.jpg", bg_status=BgStatus.PENDING,
        )
        s.add_all([stuck, fresh])
        await s.flush()
        # Явный сет updated_at подавляет onupdate → бэкдейт сохранится.
        stuck.updated_at = datetime.now(UTC) - timedelta(minutes=31)
        stuck_id, fresh_id = stuck.id, fresh.id
    swept = await sweep_stuck_wardrobe_bg(sm, minutes=30)
    assert swept == 1
    async with sm() as s:
        assert (await s.get(WardrobeItem, stuck_id)).bg_status is BgStatus.FAILED  # type: ignore[union-attr]
        assert (await s.get(WardrobeItem, fresh_id)).bg_status is BgStatus.PENDING  # type: ignore[union-attr]
