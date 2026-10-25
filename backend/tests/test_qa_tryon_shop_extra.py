"""QA-гейт 05.10: доп. проверки снятия скрытия товара Shop (`reclaim`), которых нет в
`test_shop_missed.py`. Проверки примерки товара через `/tryon` 1.x сняты вместе с ручкой 25.10.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from tests.test_shop_missed import _skip
from tests.test_tryon_shop import _auth, _product, _store, _user

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


class _BoomProvider:
    async def run(self, **_: Any) -> bytes:
        raise RuntimeError("provider down")


# ── «Мимо» ──────────────────────────────────────────────────────────────────────────────────


async def test_second_reclaim_is_404_and_reskip_can_be_reclaimed(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995559008")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, ["https://cdn.example/x.jpg"])
    await _skip(api, uid, pid)

    first = await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))
    second = await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))
    assert first.status_code == 204
    assert second.status_code == 404 and second.json()["error"] == "missed_swipe_not_found"

    # Повторный скип снова скрывает: его можно снять ещё раз.
    await _skip(api, uid, pid)
    assert (await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))).status_code == 204


async def test_reclaim_is_behind_the_shop_flag(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    uid = await _user(sm, "+79995559009")
    r = await api.post("/shop/products/1/reclaim", headers=_auth(uid))
    assert r.status_code == 404


async def test_reclaim_requires_auth(api: httpx.AsyncClient, shop_on: None) -> None:
    assert (await api.post("/shop/products/1/reclaim")).status_code == 401


async def test_reclaim_has_its_own_rate_limit(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security L-1 (05.10): reclaim за анти-DoS потолком действий Shop, отдельным ключом."""
    monkeypatch.setattr(get_settings(), "shop_action_rate_per_min", 2)
    uid = await _user(sm, "+79995559010")
    codes = [
        (await api.post("/shop/products/999999/reclaim", headers=_auth(uid))).status_code
        for _ in range(3)
    ]
    assert codes == [404, 404, 429]
