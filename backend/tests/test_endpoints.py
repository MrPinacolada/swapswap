"""Read endpoints: categories (public) + me/balance/transactions (auth) + 401 guard."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.category_service import seed_categories


async def test_categories_public(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    async with sm() as s, s.begin():
        await seed_categories(s)
    r = await api.get("/categories")
    assert r.status_code == 200
    data = r.json()
    # D-44: grouped catalog — 10 type-groups + atomic categories, each carrying its group_key.
    group_keys = {g["key"] for g in data["groups"]}
    assert {"TOPS", "BOTTOMS", "OUTERWEAR"} <= group_keys
    cats = data["categories"]
    jeans = next(c for c in cats if c["key"] == "BOTTOMS_JEANS")
    assert jeans["group_key"] == "BOTTOMS"  # D-44
    # Цена в баллах (D-02) снята вместе с Даром: в контракте её нет.
    assert "base_price_points" not in jeans
    # every atomic category maps to a declared group
    assert all(c["group_key"] in group_keys for c in cats)


async def test_categories_d56_retired_keys_stay_retired(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-56: нижнее бельё и носки ретированы (миграции a1c9e7f2b8d4/b7e2d4a9c1f3), сид ключи не
    удаляет — этот тест ловит регрессию, при которой рефактор сида молча вернёт «Бельё» в пикер."""
    async with sm() as s, s.begin():
        await seed_categories(s)
    keys = {c["key"] for c in (await api.get("/categories")).json()["categories"]}
    assert "UNDER_UNDERWEAR" not in keys and "UNDER_SOCKS" not in keys
    assert "UNDER_TIGHTS" in keys  # колготки остаются (owner call, D-56)


async def test_categories_d71_swimsuits_retired(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-71: купальники ретированы (миграция c3f8a1d6e40b) — сид их не вставляет; пляжная одежда
    (надевается ПОВЕРХ) остаётся. Ловит регрессию, при которой сид молча вернёт «Купальники»."""
    async with sm() as s, s.begin():
        await seed_categories(s)
    keys = {c["key"] for c in (await api.get("/categories")).json()["categories"]}
    assert "SWIM_SWIMSUITS" not in keys
    assert "SWIM_BEACHWEAR" in keys  # пляжная одежда остаётся разрешённой


async def test_protected_requires_auth(api: httpx.AsyncClient) -> None:
    assert (await api.get("/users/me")).status_code == 401
    assert (await api.get("/me/entitlements")).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert (await api.get("/users/me", headers=bad)).status_code == 401
