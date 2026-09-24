"""D-52: item size — user-declared, category-conditional, optional. Server validates size vs the
category's size_scale; feed filters by size (multi-select OR); catalog exposes the chip options."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemSize, ItemStatus, SizeScale
from app.models.item import Item
from app.models.user import User
from app.services.item_service import validate_size


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 60, 60)).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone, name="Аня", district="Хамовники", city="Москва", trans_border_consent=True
        )
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker[AsyncSession], key: str, scale: SizeScale | None, group: str = "TOPS"
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name=key, base_price_points=6, group_key=group, size_scale=scale)
        s.add(c)
        await s.flush()
        return c.id


async def _active_item(
    sm: async_sessionmaker[AsyncSession], owner: int, cid: int, size: ItemSize | None
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Вещь",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
            size=size,
        )
        s.add(it)
        await s.flush()
        return it.id


# ── validate_size matrix (pure) ─────────────────────────────────────────────────────────────


def test_validate_size_matrix() -> None:
    apparel = Category(size_scale=SizeScale.APPAREL)
    no_size = Category(size_scale=None)
    validate_size(apparel, None)  # optional — skip is always valid
    validate_size(no_size, None)  # one-size category, no size — valid
    validate_size(apparel, ItemSize.APPAREL_44)  # in-scale — valid
    with pytest.raises(AppError) as e1:
        validate_size(no_size, ItemSize.APPAREL_44)  # size on a scale-less category
    assert e1.value.error == "size_not_applicable"
    with pytest.raises(AppError) as e2:
        validate_size(apparel, ItemSize.SHOE_40)  # cross-scale code
    assert e2.value.error == "size_invalid_for_category"


# ── create via API (endpoint wiring + validation) ───────────────────────────────────────────


async def _post_item(
    api: httpx.AsyncClient, uid: int, cid: int, size: str | None
) -> httpx.Response:
    data = {"category_id": str(cid), "title": "Джинсы", "declared_condition": "GOOD"}
    if size is not None:
        data["size"] = size
    files = [("photos", ("a.jpg", _jpeg(), "image/jpeg"))]
    return await api.post("/items", files=files, data=data, headers=_auth(uid))


async def test_create_with_valid_size(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996000001")
    cid = await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL)
    r = await _post_item(api, uid, cid, "APPAREL_44")
    assert r.status_code == 201, r.text
    assert r.json()["size"] == "APPAREL_44"


async def test_create_skip_size_ok(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996000011")
    cid = await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL)
    r = await _post_item(api, uid, cid, None)  # «Не важно» — optional even for apparel
    assert r.status_code == 201 and r.json()["size"] is None


async def test_create_size_not_applicable(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996000021")
    cid = await _category(sm, "BAGS_BAGS", None, group="BAGS")  # scale-less
    r = await _post_item(api, uid, cid, "APPAREL_44")
    assert r.status_code == 422 and r.json()["error"] == "size_not_applicable"


async def test_create_wrong_scale_size(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79996000031")
    cid = await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL)
    r = await _post_item(api, uid, cid, "SHOE_40")  # valid enum, wrong scale for apparel
    assert r.status_code == 422 and r.json()["error"] == "size_invalid_for_category"


# ── feed filter (multi-select OR) + catalog ─────────────────────────────────────────────────


async def test_feed_size_filter_multiselect(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79996000041")
    viewer = await _user(sm, "+79996000042")
    cid = await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL)
    s44 = await _active_item(sm, owner, cid, ItemSize.APPAREL_44)
    s46 = await _active_item(sm, owner, cid, ItemSize.APPAREL_46)
    await _active_item(sm, owner, cid, ItemSize.APPAREL_48)  # not in the filter

    r = await api.get(
        "/items/feed", params={"sizes": ["APPAREL_44", "APPAREL_46"]}, headers=_auth(viewer)
    )
    assert r.status_code == 200
    assert sorted(it["id"] for it in r.json()) == sorted([s44, s46])  # OR-match, 48 excluded
    assert {it["size"] for it in r.json()} == {"APPAREL_44", "APPAREL_46"}  # size on the card


async def test_categories_exposes_size_scales(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL)
    await _category(sm, "BAGS_BAGS", None, group="BAGS")
    r = await api.get("/categories")
    assert r.status_code == 200
    body = r.json()
    scales = body["size_scales"]
    assert "APPAREL" in scales and {"code": "APPAREL_44", "label": "44 / S"} in scales["APPAREL"]
    assert scales["SHOE"][0]["label"] == "35"  # plain number for shoes; шкала с 35 (23.09)
    by_key = {c["key"]: c for c in body["categories"]}
    assert by_key["TOPS_TSHIRTS"]["size_scale"] == "APPAREL"
    assert by_key["BAGS_BAGS"]["size_scale"] is None  # one-size category


async def test_resubmit_revalidates_size(sm: async_sessionmaker[AsyncSession]) -> None:
    """QS-M12 (B-65): resubmit re-validates size against the (possibly changed) category —
    (a) explicit wrong-scale size → 422; (b) APPAREL→SHOE switch with no size arg clears a stale
    incompatible size; (c) same-scale resubmit leaves a still-valid size untouched."""
    from app.services.item_service import resubmit_item
    from app.services.storage import MemoryStorageProvider

    uid = await _user(sm, "+79990006001")
    apparel = await _category(sm, "TOPS_TSHIRTS", SizeScale.APPAREL, group="TOPS")
    shoe = await _category(sm, "FOOTWEAR_SNEAKERS", SizeScale.SHOE, group="FOOTWEAR")
    store = MemoryStorageProvider()

    async def _rejected(cid: int, size: ItemSize | None) -> int:
        async with sm() as s, s.begin():
            it = Item(
                owner_id=uid, category_id=cid, photos=["items/x.jpg"], title="x",
                status=ItemStatus.REJECTED, rejected_reason="x", size=size,
            )
            s.add(it)
            await s.flush()
            return it.id

    # (a) explicit wrong-scale size on resubmit → 422
    a = await _rejected(shoe, None)
    async with sm() as s, s.begin():
        with pytest.raises(AppError) as exc:
            await resubmit_item(
                s, item_id=a, owner_id=uid, photos_raw=None, storage=store,
                max_dim=1200, max_resubmits=2, size=ItemSize.APPAREL_44,
            )
        assert exc.value.error == "size_invalid_for_category"

    # (b) APPAREL→SHOE category switch, no size arg → stale APPAREL size cleared
    b = await _rejected(apparel, ItemSize.APPAREL_44)
    async with sm() as s, s.begin():
        it, _ = await resubmit_item(
            s, item_id=b, owner_id=uid, photos_raw=None, storage=store,
            max_dim=1200, max_resubmits=2, category_id=shoe,
        )
        assert it.category_id == shoe and it.size is None  # cleared on scale switch

    # (c) same-scale resubmit keeps a still-valid size
    c = await _rejected(apparel, ItemSize.APPAREL_44)
    async with sm() as s, s.begin():
        it, _ = await resubmit_item(
            s, item_id=c, owner_id=uid, photos_raw=None, storage=store,
            max_dim=1200, max_resubmits=2,
        )
        assert it.size == ItemSize.APPAREL_44  # untouched
