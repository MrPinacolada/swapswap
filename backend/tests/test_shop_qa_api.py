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

