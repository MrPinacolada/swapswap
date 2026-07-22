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
from app.models.enums import BgStatus, ItemStatus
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
