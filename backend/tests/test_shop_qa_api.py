"""QA 2026-09-21 (линия D, API): дыры, найденные поверх `test_shop_api.py`.

Сид и хелперы — из `test_shop_api.py` (тот же пакет tests, prepend-импорт pytest).
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_shop_api import _auth, _seed_shop, _user

from app.core.config import get_settings

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def test_product_detail_carries_group_key_like_the_feed_card(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """`ShopProductDetail(ShopProductCard)`: карточка в ленте и экран товара — одна форма, и
    гейт «Try on» (D-44) читает `group_key`. В ленте он заполнен, на экране товара — нет
    (`shop_service.product` собирает `_card(...)` без `group_key`)."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995559001")
    feed = (await api.get("/shop/feed", headers=_auth(uid))).json()["items"]
    by_id = {c["id"]: c for c in feed}
    assert by_id[ids["a2"]]["group_key"] == "OUTERWEAR"
    detail = (await api.get(f"/shop/products/{ids['a2']}", headers=_auth(uid))).json()
    assert detail["group_key"] == by_id[ids["a2"]]["group_key"], detail.get("group_key")


async def test_store_grid_cards_carry_group_key(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995559002")
    body = (await api.get(f"/shop/stores/{ids['store_a']}", headers=_auth(uid))).json()
    keys = {c["id"]: c["group_key"] for c in body["items"]}
    assert keys[ids["a2"]] == "OUTERWEAR" and keys[ids["a1"]] == "DRESSES"


async def test_feed_position_and_onboarding_complete_when_shop_is_off(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Откат флага на проде: записанное при включённом Shop наружу больше не уходит (дефект 9).

    `feed_position` нормализуется к `free` (клиент не должен приземляться в ленту, которой у
    него нет), колонка при этом не трогается, а `complete` отвечает 404, как весь `/shop/*`:
    единственный показ онбординга v2 не должен сгорать вне штатного флоу.
    """
    uid = await _user(sm, "+79995559003")
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    r = await api.put("/users/me/feed-position", headers=_auth(uid), json={"position": "main"})
    assert r.status_code == 200
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["feed_position"] == "free"
    assert me["onboarding_required"] is False
    r = await api.get("/users/me/feed-position", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["position"] == "free"
    r = await api.post("/users/me/onboarding/complete", headers=_auth(uid))
    assert r.status_code == 404 and r.json()["error"] == "not_found"

    # Флаг вернули — человек оказывается там же, где был: колонку не переписывали.
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["feed_position"] == "main"
    r = await api.post("/users/me/onboarding/complete", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["onboarding_required"] is False
