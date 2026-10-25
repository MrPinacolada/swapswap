"""D-52: item size — user-declared, category-conditional, optional. Server validates size vs the
category's size_scale; feed filters by size (multi-select OR); catalog exposes the chip options."""

from __future__ import annotations

import io

import httpx
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import SizeScale
from app.models.user import User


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
        c = Category(key=key, name=key, group_key=group, size_scale=scale)
        s.add(c)
        await s.flush()
        return c.id


# ── validate_size matrix (pure) ─────────────────────────────────────────────────────────────


# ── create via API (endpoint wiring + validation) ───────────────────────────────────────────


async def _post_item(
    api: httpx.AsyncClient, uid: int, cid: int, size: str | None
) -> httpx.Response:
    data = {"category_id": str(cid), "title": "Джинсы", "declared_condition": "GOOD"}
    if size is not None:
        data["size"] = size
    files = [("photos", ("a.jpg", _jpeg(), "image/jpeg"))]
    return await api.post("/items", files=files, data=data, headers=_auth(uid))


# ── feed filter (multi-select OR) + catalog ─────────────────────────────────────────────────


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


