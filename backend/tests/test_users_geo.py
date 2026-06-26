"""Geo-denied fallback: GET /geo/districts + PATCH /users/me (server-validated district)."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, district: str | None = None
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district=district)
        s.add(u)
        await s.flush()
        return u.id


async def test_get_cities(api: httpx.AsyncClient) -> None:
    r = await api.get("/geo/cities")
    assert r.status_code == 200
    body = r.json()
    assert "Москва" in body and "Казань" in body and len(body) >= 30


async def test_patch_me_sets_city(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330001", district=None)
    r = await api.patch("/users/me", json={"district": "Москва"}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["district"] == "Москва"
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.district == "Москва"


async def test_patch_me_rejects_unsupported_city(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330002")
    r = await api.patch("/users/me", json={"district": "Атлантида"}, headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "invalid_city"
