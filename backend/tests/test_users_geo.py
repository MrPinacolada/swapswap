"""Geo-denied fallback: GET /geo/districts + PATCH /users/me (server-validated district).
Plus B-46: coordinate→city resolution (pure) + geo-tracker auto-city on PATCH."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User
from app.services.geo import resolve_city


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


# ─────────────────────────── B-46: coordinate → city (pure) ───────────────────────────


def test_resolve_city_nearest() -> None:
    assert resolve_city(55.76, 37.62) == "Москва"  # Red Square-ish
    assert resolve_city(59.93, 30.34) == "Санкт-Петербург"
    assert resolve_city(55.79, 49.12) == "Казань"
    # A point between Samara and Tolyatti (~60 km apart) → the nearer one, not a miss.
    assert resolve_city(53.25, 50.0) in {"Самара", "Тольятти"}


def test_resolve_city_out_of_range_is_none() -> None:
    assert resolve_city(0.0, 0.0) is None  # Gulf of Guinea
    assert resolve_city(48.8566, 2.3522) is None  # Paris — no supported RF city near


def test_resolve_city_sochi_does_not_steal_krasnodar() -> None:
    """Сочи добавлен вне топ-30 (2026-09-15): 172 км до Краснодара при радиусе 120 — два
    самостоятельных города, побережье уходит в Сочи, Новороссийск остаётся за Краснодаром."""
    assert resolve_city(43.5855, 39.7231) == "Сочи"
    assert resolve_city(43.43, 39.92) == "Сочи"  # Адлер
    assert resolve_city(45.0355, 38.9753) == "Краснодар"
    assert resolve_city(44.72, 37.77) == "Краснодар"  # Новороссийск


async def test_patch_me_coords_auto_resolve_city(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-46: a granted GPS point sets the feed city automatically (geo_consent gated)."""
    async with sm() as s, s.begin():
        u = User(phone="+79993330003", geo_consent=True)
        s.add(u)
        await s.flush()
        uid = u.id
    r = await api.patch("/users/me", json={"lat": 55.76, "lon": 37.62}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["district"] == "Москва"
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        assert user.district == "Москва" and user.city == "Москва"
        assert user.lat == 55.76 and user.lon == 37.62


async def test_patch_me_coords_without_consent_rejected(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330004")  # geo_consent defaults False
    r = await api.patch("/users/me", json={"lat": 55.76, "lon": 37.62}, headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "geo_consent_required"


async def test_patch_me_coords_out_of_range_leaves_district(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """A GPS point outside launch geography doesn't set a bogus city — client falls back."""
    async with sm() as s, s.begin():
        u = User(phone="+79993330005", geo_consent=True, district=None)
        s.add(u)
        await s.flush()
        uid = u.id
    r = await api.patch("/users/me", json={"lat": 48.8566, "lon": 2.3522}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["district"] is None


def test_resolve_city_top50() -> None:
    """Топ-50 (владелец 20.10): Тула и Нижний Тагил — свои города, Химки — по-прежнему Москва."""
    assert resolve_city(54.19, 37.62) == "Тула"
    assert resolve_city(57.91, 59.98) == "Нижний Тагил"
    assert resolve_city(55.89, 37.43) == "Москва"  # Химки


async def test_patch_me_accepts_a_top50_city(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330006")
    r = await api.patch("/users/me", json={"district": "Тула"}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["district"] == "Тула"


async def test_patch_me_keeps_a_legacy_city(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Город, которого уже нет в списке, остаётся валидным: повторное сохранение — не 422."""
    uid = await _user(sm, "+79993330007", district="Атлантида")
    r = await api.patch("/users/me", json={"district": "Атлантида"}, headers=_auth(uid))
    assert r.status_code == 200
