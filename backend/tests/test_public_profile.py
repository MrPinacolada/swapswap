"""#41 public participant profile — GET /users/{id}/public + /users/{id}/items.

Properties: strict whitelist (no phone/bio/city/geo/consent), only ACTIVE items, anti-enumeration
404 for hidden (opt-out) AND non-existent ids, deleted-account tombstone, and the public_hidden
opt-out toggle via PATCH /users/me actually hiding the profile from other viewers.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _viewer(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79991110000", district="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _owner_with_items(
    sm: async_sessionmaker[AsyncSession],
    *,
    phone: str,
    active: int = 2,
    hidden: bool = False,
    deleted: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone, name="Лена", bio="секрет о себе", city="Москва", district="Хамовники",
            lat=55.7, lon=37.6, public_hidden=hidden,
        )
        if deleted:  # D-33 soft-delete already nulls name/avatar in the DB
            u.deleted_at = datetime.now(UTC)
            u.name = None
            u.avatar_url = None
        s.add(u)
        await s.flush()
        c = Category(key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(c)
        await s.flush()
        for i in range(active):
            s.add(Item(owner_id=u.id, category_id=c.id, photos=["a.jpg"], title=f"Вещь {i}",
                       status=ItemStatus.ACTIVE, price_points=9, district="Хамовники"))
        # a non-ACTIVE item that must NOT surface in the public list
        s.add(Item(owner_id=u.id, category_id=c.id, photos=["b.jpg"], title="Черновик",
                   status=ItemStatus.PENDING, district="Хамовники"))
        return u.id


async def test_public_profile_whitelist(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220001", active=2)
    r = await api.get(f"/users/{owner}/public", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == owner and body["name"] == "Лена"
    assert body["deal_count"] == 0 and body["is_deleted"] is False
    assert body["items_count"] == 2  # only ACTIVE counted
    # 152-ФЗ minimisation — none of these may ever cross the wire on a public profile
    leaks = ("phone", "bio", "city", "district", "lat", "lon", "tryon_consent", "public_hidden")
    for leaked in leaks:
        assert leaked not in body, f"{leaked} leaked into the public profile"


async def test_public_items_only_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220002", active=3)
    r = await api.get(f"/users/{owner}/items", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    items = r.json()
    assert len(items) == 3  # the PENDING draft is excluded
    assert all("distance_bucket" in it and "rejected_reason" not in it for it in items)


async def test_hidden_profile_is_404_both_endpoints(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220003", hidden=True)
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 404
    assert (await api.get(f"/users/{owner}/items", headers=_auth(viewer))).status_code == 404


async def test_nonexistent_profile_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    assert (await api.get("/users/999999/public", headers=_auth(viewer))).status_code == 404


async def test_deleted_profile_tombstone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220004", deleted=True, active=0)
    r = await api.get(f"/users/{owner}/public", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_deleted"] is True and body["name"] is None and body["avatar_url"] is None


async def test_optout_toggle_hides_profile(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    viewer = await _viewer(sm)
    owner = await _owner_with_items(sm, phone="+79992220005")
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 200
    patch = await api.patch("/users/me", json={"public_hidden": True}, headers=_auth(owner))
    assert patch.status_code == 200 and patch.json()["public_hidden"] is True
    assert (await api.get(f"/users/{owner}/public", headers=_auth(viewer))).status_code == 404
