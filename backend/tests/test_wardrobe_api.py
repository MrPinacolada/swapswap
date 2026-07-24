"""D-66: wardrobe CRUD API — add own (multipart) / from-feed (idempotent, snapshot), toggle bg &
mini-tag, delete, retry-only-when-FAILED, and the WARDROBE_ENABLED feature gate."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import BgStatus, DealStatus, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (100, 140, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flip the staged-rollout gate on for a test (default is off). monkeypatch auto-reverts, so a
    test that omits this fixture sees WARDROBE_ENABLED=False → routes 404 (the disabled case)."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        return c.id


async def _feed_item(
    sm: async_sessionmaker,
    storage: MemoryStorageProvider,
    owner_id: int,
    category_id: int,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    key = "items/feedsrc.jpg"
    await storage.put(key, _jpeg(), "image/jpeg")  # the source photo the snapshot copies
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=[key],
            title="Платье",
            status=status,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _complete_give(
    sm: async_sessionmaker, item_id: int, giver_id: int, receiver_id: int
) -> None:
    """Close a give: Item → HANDED_OVER + a COMPLETED Deal (giver→receiver). Drives given_away."""
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = ItemStatus.HANDED_OVER
        s.add(
            Deal(
                item_id=item_id,
                giver_id=giver_id,
                receiver_id=receiver_id,
                status=DealStatus.COMPLETED,
            )
        )


async def test_add_own_item_enqueues_bg_and_lists(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    uid = await _user(sm, "+79995550001")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "title": "Моя футболка"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source_type"] == "OWN"
    assert body["group_key"] == "TOPS"
    assert body["title"] == "Моя футболка"
    assert body["bg_status"] == "PENDING"
    assert body["has_cutout"] is False
    assert bg_enqueued == [body["id"]]

    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.status_code == 200
    assert [i["id"] for i in lr.json()] == [body["id"]]


async def test_add_from_feed_idempotent_snapshots(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    owner = await _user(sm, "+79995550011")
    taker = await _user(sm, "+79995550012")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, owner, cid)

    r1 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r1.status_code == 201, r1.text
    b1 = r1.json()
    assert b1["source_type"] == "FEED_ITEM"
    assert b1["item_id"] == item
    assert b1["title"] == "Платье"  # snapshot of Item.title
    assert b1["group_key"] == "DRESSES"  # inherited from the source category

    r2 = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r2.status_code == 201
    assert r2.json()["id"] == b1["id"]  # idempotent — same row
    assert bg_enqueued == [b1["id"]]  # enqueued once (only on the fresh add)


async def test_add_from_feed_rejects_hidden_item(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    owner = await _user(sm, "+79995550021")
    taker = await _user(sm, "+79995550022")
    cid = await _category(sm)
    pending = await _feed_item(sm, mem_storage, owner, cid, status=ItemStatus.PENDING)
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": pending})
    assert r.status_code == 422
    assert r.json()["error"] == "item_not_addable"


async def test_add_from_feed_unreadable_photo_is_422_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    # Source item references a photo key that was never uploaded (bad/purged key, or a legacy
    # external URL that can't be fetched) → snapshot read fails → graceful 422, never a 500.
    owner = await _user(sm, "+79995550101")
    taker = await _user(sm, "+79995550102")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/never-uploaded.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item = it.id
    r = await api.post("/wardrobe/items/from-feed", headers=_auth(taker), json={"item_id": item})
    assert r.status_code == 422
    assert r.json()["error"] == "item_not_addable"


async def test_toggle_display_and_group(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550031")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    dr = await api.patch(
        f"/wardrobe/items/{wid}/display-mode",
        headers=_auth(uid),
        json={"display_mode": "ORIGINAL"},
    )
    assert dr.status_code == 200 and dr.json()["display_mode"] == "ORIGINAL"

    gr = await api.patch(
        f"/wardrobe/items/{wid}/group", headers=_auth(uid), json={"group_key": "BOTTOMS"}
    )
    assert gr.status_code == 200 and gr.json()["group_key"] == "BOTTOMS"


async def test_delete_item(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550041")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    assert (await api.delete(f"/wardrobe/items/{wid}", headers=_auth(uid))).status_code == 204
    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.json() == []


async def test_retry_bg_only_when_failed(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550051")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    wid = r.json()["id"]

    # PENDING → retry rejected (nothing failed yet)
    assert (
        await api.post(f"/wardrobe/items/{wid}/retry-bg-removal", headers=_auth(uid))
    ).status_code == 409

    # force FAILED, then a retry re-queues it → back to PENDING, one retry consumed
    async with sm() as s, s.begin():
        wi = await s.get(WardrobeItem, wid)
        assert wi is not None
        wi.bg_status = BgStatus.FAILED

    rr = await api.post(f"/wardrobe/items/{wid}/retry-bg-removal", headers=_auth(uid))
    assert rr.status_code == 200 and rr.json()["bg_status"] == "PENDING"
    async with sm() as s:
        wi = await s.get(WardrobeItem, wid)
        assert wi is not None and wi.bg_retry_count == 1


async def test_wardrobe_routes_404_when_disabled(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79995550061")
    # no enable_wardrobe fixture → WARDROBE_ENABLED default False → the whole feature is invisible
    assert (await api.get("/wardrobe/items", headers=_auth(uid))).status_code == 404


async def test_given_away_true_when_owner_was_giver(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # A owns the item, adds it to their own wardrobe as a FEED_ITEM, then gives it to B.
    giver = await _user(sm, "+79995550071")
    receiver = await _user(sm, "+79995550072")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r.status_code == 201, r.text
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    lr = await api.get("/wardrobe/items", headers=_auth(giver))
    assert lr.status_code == 200
    row = next(i for i in lr.json() if i["item_id"] == item)
    assert row["given_away"] is True  # A was giver + Item HANDED_OVER → grey «Отдана»


async def test_given_away_on_from_feed_readd_response(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # The idempotent from-feed RESPONSE must also carry given_away, not just GET /items — else a
    # re-add after the give contradicts the grid (review finding).
    giver = await _user(sm, "+79995550073")
    receiver = await _user(sm, "+79995550074")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r.status_code == 201 and r.json()["given_away"] is False  # not given yet
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    r2 = await api.post("/wardrobe/items/from-feed", headers=_auth(giver), json={"item_id": item})
    assert r2.status_code == 201
    assert r2.json()["given_away"] is True  # re-add response reflects the completed give


async def test_given_away_false_for_receiver(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    # A gives the item to B; B adds it to their wardrobe. B held it → never painted.
    giver = await _user(sm, "+79995550081")
    receiver = await _user(sm, "+79995550082")
    cid = await _category(sm)
    item = await _feed_item(sm, mem_storage, giver, cid)

    r = await api.post("/wardrobe/items/from-feed", headers=_auth(receiver), json={"item_id": item})
    assert r.status_code == 201, r.text
    await _complete_give(sm, item, giver_id=giver, receiver_id=receiver)

    lr = await api.get("/wardrobe/items", headers=_auth(receiver))
    assert lr.status_code == 200
    row = next(i for i in lr.json() if i["item_id"] == item)
    assert row["given_away"] is False  # B was receiver, not giver → normal


async def test_given_away_false_for_own(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    # An OWN item has no source Item (item_id None) → can never be a completed give.
    uid = await _user(sm, "+79995550091")
    r = await api.post(
        "/wardrobe/items", headers=_auth(uid), files={"photo": ("x.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 201
    assert r.json()["given_away"] is False

    lr = await api.get("/wardrobe/items", headers=_auth(uid))
    assert lr.json()[0]["given_away"] is False
