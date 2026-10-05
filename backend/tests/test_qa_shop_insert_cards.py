"""QA 05.10: краевые случаи карточки образа, дуэли и пушей по сохранённому в Shop.

Тесты с `xfail(strict=True)` фиксируют найденные дефекты: когда дефект починят, они начнут
проходить и strict-xfail упадёт — тогда маркер снять.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.look import Look
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import push_service, shop_saved_push
from app.services.geo import SUPPORTED_CITIES
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (240, 320), (120, 140, 200)).save(buf, "JPEG")
    return buf.getvalue()


async def _world(sm: SM, storage: MemoryStorageProvider, phone: str) -> tuple[int, dict[str, int]]:
    async with sm() as s, s.begin():
        for key, group in (("JEANS_STRAIGHT", "BOTTOMS"), ("TOPS_JUMPERS", "TOPS")):
            if (await s.scalar(select(Category).where(Category.key == key))) is None:
                s.add(Category(key=key, name=key, base_price_points=9, group_key=group))
        u = User(phone=phone, name="Аня", city="Москва")
        st = ShopStore(
            connector_key=f"admitad_q{phone[-4:]}",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=f"q{phone[-4:]}",
            name="Befree",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add_all([u, st])
        await s.flush()
        ids: dict[str, int] = {}
        for key, cat, title in (
            ("jeans", "JEANS_STRAIGHT", "Джинсы прямые"),
            ("jumper", "TOPS_JUMPERS", "Джемпер с шерстью"),
        ):
            pkey = f"shop/{st.id}/{key}/0.jpg"
            await storage.put(pkey, _jpeg(), "image/jpeg")
            p = ShopProduct(
                store_id=st.id,
                external_key=f"{key}-{phone}",
                title=title,
                category_key=cat,
                price=3000,
                pictures=[{"src": f"https://cdn.example/{key}.jpg", "preview_key": pkey}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
            )
            s.add(p)
            await s.flush()
            ids[key] = p.id
        return u.id, ids


async def _save(sm: SM, uid: int, pid: int) -> None:
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=3000))


def _apply_body(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": card["title"],
        "signature": card["signature"],
        "members": [
            {"slot": m["slot"], "product_id": m["product"]["id"]}
            if m["product"]
            else {"slot": m["slot"], "wardrobe_item_id": m["wardrobe_item_id"]}
            for m in card["members"]
        ],
    }


async def _counts(sm: SM, uid: int) -> tuple[int, int]:
    async with sm() as s:
        wi = await s.scalar(select(func.count()).where(WardrobeItem.user_id == uid))
        looks = await s.scalar(select(func.count()).where(Look.user_id == uid))
    return int(wi or 0), int(looks or 0)


# ── Карточка образа: «Примерить в гардеробе» ──────────────────────────────────────────────────


async def test_apply_with_foreign_wardrobe_item_is_404_and_leaves_nothing(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    on: None,
) -> None:
    uid, ids = await _world(sm, mem_storage, "+79995557001")
    other, oids = await _world(sm, mem_storage, "+79995557002")
    await _save(sm, other, oids["jeans"])
    # У второго человека в шкафу есть вещь; первый пытается положить её в свой образ.
    card = (await api.get("/shop/look-card", headers=_auth(other))).json()
    r = await api.post("/shop/look-card/apply", headers=_auth(other), json=_apply_body(card))
    assert r.status_code == 200, r.text
    async with sm() as s:
        foreign = await s.scalar(select(WardrobeItem.id).where(WardrobeItem.user_id == other))
    bg_enqueued.clear()

    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={
            "title": "x",
            "signature": "x",
            "members": [
                {"slot": "BOTTOM", "product_id": ids["jeans"]},
                {"slot": "TOP", "wardrobe_item_id": foreign},
            ],
        },
    )

    assert r.status_code == 404
    # Транзакция откатилась целиком: ни образа, ни половины вещей, ни постановок вырезки.
    assert await _counts(sm, uid) == (0, 0)
    assert bg_enqueued == []


async def test_apply_at_look_cap_is_422_and_adds_no_products(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_max_looks", 1)
    uid, ids = await _world(sm, mem_storage, "+79995557003")
    await _save(sm, uid, ids["jeans"])
    async with sm() as s, s.begin():
        s.add(Look(user_id=uid, title="мой"))

    card = (await api.get("/shop/look-card", headers=_auth(uid))).json()
    assert card is not None
    r = await api.post("/shop/look-card/apply", headers=_auth(uid), json=_apply_body(card))

    assert r.status_code == 422 and r.json()["error"] == "wardrobe_looks_full"
    assert await _counts(sm, uid) == (0, 1)
    assert bg_enqueued == []


async def test_apply_twice_is_idempotent_for_products_but_not_for_looks(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    on: None,
) -> None:
    """Двойной тап / повтор после таймаута: вещи не дублируются (уникальный индекс + лок), а
    образ создаётся второй раз. Фиксируем текущее поведение."""
    uid, ids = await _world(sm, mem_storage, "+79995557004")
    await _save(sm, uid, ids["jeans"])
    card = (await api.get("/shop/look-card", headers=_auth(uid))).json()
    body = _apply_body(card)
    r1 = await api.post("/shop/look-card/apply", headers=_auth(uid), json=body)
    r2 = await api.post("/shop/look-card/apply", headers=_auth(uid), json=body)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["added"] == 0
    wi, looks = await _counts(sm, uid)
    assert wi == len(body["members"])
    assert looks == 2  # повтор = второй одинаковый образ


# ── Пуши по сохранённому: окно 9–11 по городу против тихих часов по Москве ─────────────────────


def _utc_for_local_hour(city: str, hour: int) -> datetime:
    """UTC-момент, когда в городе `hour`:30 по местному времени (06.10.2026)."""
    from zoneinfo import ZoneInfo

    local = datetime(2026, 10, 6, hour, 30, tzinfo=ZoneInfo(shop_saved_push.CITY_TZ[city]))
    return local.astimezone(UTC)


def test_every_city_has_a_deliverable_window_hour() -> None:
    """QA 05.10 (H-2): окно 9–11 считается по поясу города, а тихие часы push_service — по
    Москве. Пуши по сохранённому сами держат дневное окно и передают `window_checked=True`, чтобы
    московские тихие часы не съели окно восточных городов. Проверяем обе половины."""
    import inspect

    for city in SUPPORTED_CITIES:
        for h in shop_saved_push.WINDOW_HOURS:
            assert shop_saved_push.local_now(city, _utc_for_local_hour(city, h)).hour == h
    src = inspect.getsource(shop_saved_push)
    assert src.count("push_service.notify(") == src.count("window_checked=True")
    assert "not window_checked and is_quiet(settings, city)" in inspect.getsource(push_service)


async def test_quiet_drop_is_not_remembered_and_retries_next_hour(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sent=0 (тихие часы, ошибка провайдера) не ставит дневной ключ и не помечает падение цены
    отправленным — следующий час окна пробует снова."""
    from redis.asyncio import Redis

    from app.models.device_token import DeviceToken

    calls: list[dict[str, Any]] = []
    results = [push_service.NotifyResult(sent=0, quiet=1), push_service.NotifyResult(sent=1)]

    async def fake_notify(_sm: Any, **kw: Any) -> push_service.NotifyResult:
        calls.append(kw)
        return results[len(calls) - 1]

    monkeypatch.setattr(push_service, "notify", fake_notify)
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s, s.begin():
            if (await s.scalar(select(Category).where(Category.key == "JEANS_STRAIGHT"))) is None:
                s.add(
                    Category(
                        key="JEANS_STRAIGHT",
                        name="Джинсы",
                        base_price_points=9,
                        group_key="BOTTOMS",
                    )
                )
            u = User(phone="+79995557010", name="Аня", city="Москва", trans_border_consent=True)
            st = ShopStore(
                connector_key="admitad_q7010",
                network=ShopNetwork.ADMITAD,
                ready_for_feed=True,
                external_id="q7010",
                name="Befree",
                placement=ShopPlacement.MAIN,
                enabled=True,
            )
            s.add_all([u, st])
            await s.flush()
            s.add(DeviceToken(user_id=u.id, token="tok-q7010", platform="fcm"))
            p = ShopProduct(
                store_id=st.id,
                external_key="q7010",
                title="Джинсы прямые",
                category_key="JEANS_STRAIGHT",
                price=3000,
                pictures=["https://cdn.example/q.jpg"],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
            )
            s.add(p)
            await s.flush()
            s.add(ShopFavorite(user_id=u.id, product_id=p.id, saved_price=4000))
        nine = datetime(2026, 10, 6, 6, 13, tzinfo=UTC)  # 09:13 МСК
        ten = datetime(2026, 10, 6, 7, 13, tzinfo=UTC)  # 10:13 МСК
        await shop_saved_push.run(sm, r, now=nine)
        stats = await shop_saved_push.run(sm, r, now=ten)
        assert len(calls) == 2 and stats["price_drop"] == 1
    finally:
        await r.aclose()


async def test_duel_ignores_unknown_and_dead_fresh_ids(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, on: None
) -> None:
    uid, ids = await _world(sm, mem_storage, "+79995557011")
    r = await api.get("/shop/duel?fresh=999999999&fresh=999999998", headers=_auth(uid))
    assert r.status_code == 200 and r.json() is None
    # Отрицательные id режет валидация запроса.
    assert (await api.get("/shop/duel?fresh=-1", headers=_auth(uid))).status_code == 422
    r = await api.get("/shop/duel?fresh=abc", headers=_auth(uid))
    assert r.status_code == 422
