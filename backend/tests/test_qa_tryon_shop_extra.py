"""QA-гейт 05.10: доп. проверки примерки товара Shop и полки «Мимо», которых нет в
`test_tryon_shop.py` / `test_shop_missed.py`.

Провайдер — заглушка (autouse-фикстура conftest), платных вызовов нет.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import billing_service, wardrobe_service
from app.services import tryon as tryon_service
from app.services.storage import MemoryStorageProvider
from tests.test_shop_missed import _skip
from tests.test_tryon_shop import RED, _auth, _pictures, _post, _product, _store, _user

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _balance(sm: SM, uid: int) -> int:
    return await billing_service.get_balance(sm, get_settings(), uid)


async def _day_count(uid: int) -> int:
    from app.api.tryon import _day_cap_key

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        return int(await client.get(_day_cap_key(uid)) or 0)
    finally:
        await client.aclose()


class _BoomProvider:
    async def run(self, **_: Any) -> bytes:
        raise RuntimeError("provider down")


async def test_product_provider_failure_refunds_credit_and_day_slot(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79995559001")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    before = await _balance(sm, uid)
    monkeypatch.setattr(tryon_service, "make_tryon_provider", lambda _s: _BoomProvider())

    with pytest.raises(RuntimeError, match="provider down"):
        await _post(api, uid, product_id=pid)

    assert await _balance(sm, uid) == before
    assert await _day_count(uid) == 0
    assert not any(k.startswith(("tryon-src/", "tryon/")) for k in mem_storage.store)
    async with sm() as s:
        assert (await s.scalars(select(TryOnResult))).all() == []
        failed = (
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "tryon_failed")
            )
        ).one()
    assert failed.props is not None and failed.props["source"] == "shop"
    assert "product_id" not in failed.props
    # Волна 0 SWAP 2.0 (§2.1, tester MINOR-6): кредит человеку вернули, а вызов fashn оплачен —
    # строка расхода записана ДО вызова и откат запроса её не унёс; результата нет, `ref_id` пуст.
    from app.models.feature_usage import FeatureUsage

    async with sm() as s:
        usage = (
            await s.scalars(select(FeatureUsage).where(FeatureUsage.feature == "tryon_feed"))
        ).all()
    assert [(u.user_id, u.calls, u.ref_id, u.funding) for u in usage] == [(uid, 1, None, "d55")]


async def test_no_credits_refuses_before_touching_the_store_cdn(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79995559002")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    calls: list[int] = []

    async def _spy(*_: Any, **__: Any) -> None:
        calls.append(1)
        return None

    async def _zero(*_: Any, **__: Any) -> int:
        return 0

    monkeypatch.setattr(wardrobe_service, "shop_frame_bytes", _spy)
    monkeypatch.setattr(billing_service, "get_balance", _zero)
    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 402
    assert calls == []


async def test_product_needs_trans_border_consent(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    async with sm() as s, s.begin():
        u = User(phone="+79995559003", name="Аня", trans_border_consent=False)
        s.add(u)
        await s.flush()
        uid = u.id
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))

    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 403 and r.json()["error"] == "trans_border_consent_required"


async def test_kids_store_placement_is_not_tried_on_and_costs_nothing(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Ветка по размещению магазина (без `attrs.branch`) тоже детская."""
    uid = await _user(sm, "+79995559004")
    store_id = await _store(sm, placement=ShopPlacement.KIDS)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    before = await _balance(sm, uid)

    card = await api.get(f"/shop/products/{pid}", headers=_auth(uid))
    r = await _post(api, uid, product_id=pid)

    assert card.status_code == 200 and card.json()["tryon_available"] is False
    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"
    assert await _balance(sm, uid) == before
    assert await _day_count(uid) == 0


async def test_product_without_category_is_not_tried_on(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995559005")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, pid)
        assert prod is not None
        prod.category_key = None
        prod.status = ShopProductStatus.ACTIVE
    before = await _balance(sm, uid)

    r = await _post(api, uid, product_id=pid)

    assert r.status_code in (404, 422)
    assert await _balance(sm, uid) == before


async def test_result_survives_product_removal(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """ON DELETE SET NULL: товар ушёл из каталога, оплаченный результат остаётся."""
    uid = await _user(sm, "+79995559006")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    assert (await _post(api, uid, product_id=pid)).status_code == 200

    async with sm() as s, s.begin():
        await s.execute(delete(ShopProduct).where(ShopProduct.id == pid))
    r = await api.get("/tryon/results", headers=_auth(uid))

    assert r.status_code == 200
    assert [(x["item_id"], x["product_id"]) for x in r.json()] == [(None, None)]


async def test_old_client_item_tryon_still_answers_without_product(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Старый клиент шлёт только `item_id`: отсутствие вещи по-прежнему 404 `item_unavailable`,
    а не 422 про выбор цели."""
    uid = await _user(sm, "+79995559007")
    r = await _post(api, uid, item_id=987654)
    assert r.status_code == 404 and r.json()["error"] == "item_unavailable"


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


async def test_missed_requires_auth(api: httpx.AsyncClient, shop_on: None) -> None:
    assert (await api.get("/shop/missed")).status_code == 401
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
