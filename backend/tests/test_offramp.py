"""§6 off-ramp (D-51, feed-algorithm.md §6): the worker flags unclaimed ACTIVE items (≥7d, zero
response) for the charity/keep/remove offer; the owner replies via POST /items/{id}/handoff. Only
an explicit tap acts — never auto-removal. Race-guarded, idempotent, isolated CHARITY_PENDING."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.storage import MemoryStorageProvider
from app.workers import feed_ranking as feed_worker


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_TSHIRTS", name="Футболки", base_price_points=6, group_key="TOPS")
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    *,
    favorite_count: int = 0,
    request_count: int = 0,
    needs_handoff: bool = False,
    offer_count: int = 0,
    activated_days_ago: float | None = None,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Футболка",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        it.favorite_count = favorite_count
        it.request_count = request_count
        it.needs_handoff = needs_handoff
        it.handoff_offer_count = offer_count
        if activated_days_ago is not None:  # backdate the liquidity clock so it's «old enough»
            it.activated_at = datetime.now(UTC) - timedelta(days=activated_days_ago)
        return it.id


# ── worker: who gets offered ─────────────────────────────────────────────────────────────────


async def test_offer_flags_only_eligible(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79994000001")
    cid = await _category(sm)
    eligible = await _item(sm, owner, cid, activated_days_ago=8)  # ACTIVE, no response, old → offer
    too_fresh = await _item(sm, owner, cid, activated_days_ago=2)  # within the window → skip
    has_fav = await _item(sm, owner, cid, activated_days_ago=8, favorite_count=1)  # «works» → skip
    has_req = await _item(sm, owner, cid, activated_days_ago=8, request_count=1)  # «works» → skip
    capped = await _item(sm, owner, cid, activated_days_ago=8, offer_count=2)  # re-ask cap → skip

    async with sm() as s, s.begin():
        offers = await feed_worker.offer_handoff(s)
    assert [item_id for item_id, _owner in offers] == [eligible]
    async with sm() as s:
        it = await s.get(Item, eligible)
        assert it is not None
        assert it.needs_handoff is True
        assert it.handoff_offer_count == 1
        assert it.handoff_offer_version == feed_worker.HANDOFF_OFFER_VERSION
        for other in (too_fresh, has_fav, has_req, capped):
            assert (await s.get(Item, other)).needs_handoff is False


async def test_offer_is_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79994000011")
    cid = await _category(sm)
    await _item(sm, owner, cid, activated_days_ago=8)
    async with sm() as s, s.begin():
        first = await feed_worker.offer_handoff(s)
    assert len(first) == 1
    async with sm() as s, s.begin():
        again = await feed_worker.offer_handoff(s)  # already flagged (needs_handoff true) → skip
    assert again == []


# ── endpoint: the three choices + guards ─────────────────────────────────────────────────────


async def test_handoff_keep_returns_to_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79994000021")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=True, activated_days_ago=8)
    r = await api.post(f"/items/{item}/handoff", json={"choice": "keep"}, headers=_auth(owner))
    assert r.status_code == 204
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE and it.needs_handoff is False


async def test_handoff_charity_sets_intent_and_leaves_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79994000031")
    viewer = await _user(sm, "+79994000032")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=True, activated_days_ago=8)
    r = await api.post(f"/items/{item}/handoff", json={"choice": "charity"}, headers=_auth(owner))
    assert r.status_code == 204
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None
        assert it.status == ItemStatus.CHARITY_PENDING  # NOT HANDED_OVER (liquidity metric)
        assert it.charity_intent_at is not None  # recorded intent for the future partner epic
        assert it.needs_handoff is False
    feed = await api.get("/items/feed", headers=_auth(viewer))
    assert all(row["id"] != item for row in feed.json())  # out of the deck (not ACTIVE)


async def test_handoff_remove_withdraws_item(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Off-ramp «убрать» уводит вещь в WITHDRAWN, а не удаляет строку (иначе провал вымывается
    из знаменателя 72ч-метрики). И снимает needs_handoff — раньше флаг гасило само удаление,
    без этого повторный /handoff вернул бы ложное 409 «кто-то откликнулся»."""
    owner = await _user(sm, "+79994000041")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=True, activated_days_ago=8)
    r = await api.post(f"/items/{item}/handoff", json={"choice": "remove"}, headers=_auth(owner))
    assert r.status_code == 204
    async with sm() as s:
        row = await s.get(Item, item)
        assert row is not None
        assert row.status == ItemStatus.WITHDRAWN
        assert row.needs_handoff is False
        assert row.activated_at is not None  # знаменатель метрики цел — ради этого всё и делалось


async def test_handoff_race_guard_when_someone_responded(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79994000051")
    cid = await _category(sm)
    # a favorite landed AFTER the offer was made → the premise is void
    item = await _item(sm, owner, cid, needs_handoff=True, favorite_count=1, activated_days_ago=8)
    r = await api.post(f"/items/{item}/handoff", json={"choice": "charity"}, headers=_auth(owner))
    assert r.status_code == 409 and r.json()["error"] == "someone_responded"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None
        assert it.status == ItemStatus.ACTIVE  # stale «charity» choice NOT applied
        assert it.needs_handoff is False  # flag cleared → re-surfaces, no stuck offer


async def test_handoff_replay_is_conflict(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79994000061")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=False, activated_days_ago=8)  # no live offer
    r = await api.post(f"/items/{item}/handoff", json={"choice": "keep"}, headers=_auth(owner))
    assert r.status_code == 409 and r.json()["error"] == "no_offer"


async def test_handoff_not_owner_is_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79994000071")
    stranger = await _user(sm, "+79994000072")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=True, activated_days_ago=8)
    r = await api.post(f"/items/{item}/handoff", json={"choice": "remove"}, headers=_auth(stranger))
    assert r.status_code == 404  # not your item — no existence leak, and it isn't deleted
    async with sm() as s:
        assert await s.get(Item, item) is not None


async def test_handoff_flag_hidden_from_non_owner(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """M1 (security gate): needs_handoff is OWNER-only. The public ACTIVE detail must not leak
    «эту вещь никто не хочет» to a stranger, only to the owner (who renders the off-ramp prompt)."""
    owner = await _user(sm, "+79994000091")
    stranger = await _user(sm, "+79994000092")
    cid = await _category(sm)
    item = await _item(sm, owner, cid, needs_handoff=True, activated_days_ago=8)
    assert (await api.get(f"/items/{item}", headers=_auth(owner))).json()["needs_handoff"] is True
    other = await api.get(f"/items/{item}", headers=_auth(stranger))
    assert other.status_code == 200 and other.json()["needs_handoff"] is False


# ── retention: CHARITY_PENDING is retained, not purged (QS-M15) ───────────────────────────────


async def test_charity_pending_photos_and_geo_retained(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """QS-M15 (B-65): CHARITY_PENDING is deliberately OUTSIDE retention's _ITEM_TERMINAL — photos
    + precise geo are retained for the future partner epic. Guards against a regression that adds it
    to the terminal set (the D-51 promise would break with zero other test failure)."""
    from app.workers import retention

    owner = await _user(sm, "+79994000201")
    cid = await _category(sm)
    await mem_storage.put("items/charity.jpg", b"x", "image/jpeg")
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner, category_id=cid, photos=["items/charity.jpg"], title="x",
            status=ItemStatus.CHARITY_PENDING, geo_pinned=True, lat=55.7, lon=37.6,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        it.terminal_at = datetime.now(UTC) - timedelta(days=999)  # even ancient → still retained
        iid = it.id
    assert await retention.purge_item_photos(sm, mem_storage, days=7, batch=50) == 0
    assert await retention.purge_precise_geo(sm, days=7) == 0
    async with sm() as s:
        it = await s.get(Item, iid)
        assert it is not None
        assert it.photos == ["items/charity.jpg"]  # kept
        assert it.geo_pinned is True and it.lat is not None  # kept
