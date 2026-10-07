"""Пуши по сохранённому в Shop (05.10): «подешевела» и «нет в продаже, нашли похожую».

Правила холста: окно 9–11 по городу каждый день, не больше одного пуша в день и трёх за неделю,
«подешевела» от −10 % и −300 ₽ сразу, «нет в продаже» только с похожей, текст «подешевела» с
категорией и магазином, без цены.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.device_token import DeviceToken
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.services import feed_profile, push_service, shop_look_card, shop_saved_push
from app.services.feed_profile import CandidateFeatures
from app.services.shop_saved_push import price_drop_body

SM = async_sessionmaker[AsyncSession]
# 07:30 UTC = 10:30 по Москве: окно открыто. 12:00 UTC = 15:00 — закрыто.
IN_WINDOW = datetime(2026, 10, 6, 7, 30, tzinfo=UTC)
OUT_OF_WINDOW = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)


# ── Текст ─────────────────────────────────────────────────────────────────────────────────────


def test_price_drop_text_matches_the_owner_examples() -> None:
    assert (
        price_drop_body("Джинсы прямые со средней посадкой", "Befree", 3)
        == "Джинсы из Befree и ещё 3 вещи из сохранённых стали дешевле."
    )
    assert price_drop_body("Платье миди изо льна", "Love Republic", 0) == (
        "Платье из Love Republic стало дешевле."
    )
    assert price_drop_body("Куртка утеплённая", "SELA", 0) == "Куртка из SELA стала дешевле."
    assert price_drop_body("Джемпер флисовый", "Спортмастер", 0) == (
        "Джемпер из Спортмастер стал дешевле."
    )
    assert price_drop_body("Юбка", "A", 1).endswith("и ещё 1 вещь из сохранённых стали дешевле.")
    assert "5 вещей" in (price_drop_body("Юбка", "A", 5) or "")
    assert "11 вещей" in (price_drop_body("Юбка", "A", 11) or "")


def test_no_price_and_no_brand_word_in_text() -> None:
    body = price_drop_body("Платье", "Магазин", 2) or ""
    assert "₽" not in body and "Реклама" not in body
    # Латиница первым словом — это бренд, а не категория: типовой текст.
    assert price_drop_body("Outventure джемпер", "X", 0) is None
    # Длинный магазин выпадает из текста, а не режет его.
    long_store = "Очень длинное название магазина " * 3
    body = price_drop_body("Платье", long_store, 2) or ""
    assert body.startswith("Платье и ещё 2 вещи") and len(body) <= shop_saved_push.BODY_MAX


def test_drop_threshold_needs_both_share_and_rubles() -> None:
    assert shop_saved_push.is_drop(5000, 4500)  # −500 ₽ и −10 %
    assert not shop_saved_push.is_drop(5000, 4600)  # −400 ₽, но −8 %
    assert not shop_saved_push.is_drop(2000, 1750)  # −12,5 %, но −250 ₽


# ── Рассылка ─────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
async def redis() -> Any:
    """Свой клиент на цикл событий теста: общий из `app.core.redis` привязан к первому циклу."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake_notify(_sm: Any, **kw: Any) -> push_service.NotifyResult:
        calls.append(kw)
        return push_service.NotifyResult(sent=1)

    monkeypatch.setattr(push_service, "notify", fake_notify)
    return calls


async def _world(sm: SM, phone: str, *, city: str = "Москва") -> tuple[int, int]:
    async with sm() as s, s.begin():
        if (await s.scalar(select(Category).where(Category.key == "JEANS_STRAIGHT"))) is None:
            s.add(
                Category(
                    key="JEANS_STRAIGHT", name="Джинсы", base_price_points=9, group_key="BOTTOMS"
                )
            )
        u = User(phone=phone, name="Аня", city=city, trans_border_consent=True)
        st = ShopStore(
            connector_key=f"admitad_{phone[-4:]}",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=phone[-4:],
            name="Befree",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add_all([u, st])
        await s.flush()
        s.add(DeviceToken(user_id=u.id, token=f"tok-{phone}", platform="fcm"))
        return u.id, st.id


async def _product(sm: SM, store_id: int, key: str, price: int, **kw: Any) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key=key,
            title=kw.pop("title", f"Джинсы {key}"),
            category_key=kw.pop("category_key", "JEANS_STRAIGHT"),
            price=price,
            pictures=[f"https://cdn.example/{key}.jpg"],
            out_url="https://ad.example/g/?subid={subid}",
            status=kw.pop("status", ShopProductStatus.ACTIVE),
            **kw,
        )
        s.add(p)
        await s.flush()
        return p.id


async def _save(sm: SM, uid: int, pid: int, saved_price: int) -> None:
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=saved_price))


async def test_price_drop_push_in_window_once_a_day(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, "+79995554001")
    big = await _product(sm, st, "big", 3000)
    small = await _product(sm, st, "small", 4400)
    await _save(sm, uid, big, 4000)  # −1000 ₽
    await _save(sm, uid, small, 5000)  # −600 ₽, −12 %

    assert (await shop_saved_push.run(sm, redis, now=OUT_OF_WINDOW))["price_drop"] == 0
    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW)

    assert stats["price_drop"] == 1
    assert len(sent) == 1
    call = sent[0]
    assert call["event_type"] == "shop:price_drop" and call["entity_id"] == big
    assert call["body"] == "Джинсы из Befree и ещё 1 вещь из сохранённых стали дешевле."
    # Второй проход в том же окне — дневной потолок.
    await shop_saved_push.run(sm, redis, now=IN_WINDOW)
    assert len(sent) == 1


async def test_same_drop_is_not_repeated_but_a_new_drop_is(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, "+79995554002")
    pid = await _product(sm, st, "a", 3000)
    await _save(sm, uid, pid, 4000)
    await shop_saved_push.run(sm, redis, now=IN_WINDOW)
    tomorrow = IN_WINDOW.replace(day=7)

    await shop_saved_push.run(sm, redis, now=tomorrow)
    assert len(sent) == 1  # цена та же — молчим

    async with sm() as s, s.begin():
        await s.execute(update(ShopProduct).where(ShopProduct.id == pid).values(price=2500))
    await shop_saved_push.run(sm, redis, now=tomorrow.replace(day=8))
    assert len(sent) == 2


async def test_week_cap_is_three(sm: SM, redis: Redis, sent: list[dict[str, Any]]) -> None:
    uid, st = await _world(sm, "+79995554003")
    for day in range(6, 11):
        pid = await _product(sm, st, f"d{day}", 3000)
        await _save(sm, uid, pid, 4000)
        await shop_saved_push.run(sm, redis, now=IN_WINDOW.replace(day=day))
    assert len(sent) == 3


async def test_gone_push_only_with_a_similar_one(
    sm: SM, redis: Redis, sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, st = await _world(sm, "+79995554004")
    gone = await _product(sm, st, "gone", 3000, status=ShopProductStatus.SOLD_OUT)
    await _save(sm, uid, gone, 3000)
    blue = await _product(sm, st, "blue", 3200)
    far = await _product(sm, st, "far", 5000)  # дальше ±30 %
    attrs = {
        gone: (("color1", "BLUE"), ("style", "casual")),
        blue: (("color1", "BLUE"),),
        far: (("color1", "BLUE"), ("style", "casual")),
    }

    async def fake_features(_s: Any, ids: Any, _st: Any = None) -> dict[int, CandidateFeatures]:
        return {
            i: CandidateFeatures(
                id=i, group="BOTTOMS", atom="JEANS_STRAIGHT", attrs=attrs.get(i, ())
            )
            for i in ids
        }

    monkeypatch.setattr(feed_profile, "shop_features", fake_features)

    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW)

    assert stats["gone"] == 1
    assert sent[0]["event_type"] == "shop:gone" and sent[0]["entity_id"] == blue
    assert sent[0].get("body") is None  # типовой текст


async def test_gone_without_similar_stays_silent(
    sm: SM, redis: Redis, sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, st = await _world(sm, "+79995554005")
    gone = await _product(sm, st, "gone", 3000, status=ShopProductStatus.SOLD_OUT)
    await _save(sm, uid, gone, 3000)
    await _product(sm, st, "other", 3000)

    async def fake_features(_s: Any, ids: Any, _st: Any = None) -> dict[int, CandidateFeatures]:
        # Совпадает только категория: этого мало.
        return {
            i: CandidateFeatures(
                id=i,
                group="BOTTOMS",
                atom="JEANS_STRAIGHT",
                attrs=(("color1", "BLUE" if i == gone else "RED"),),
            )
            for i in ids
        }

    monkeypatch.setattr(feed_profile, "shop_features", fake_features)

    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW)

    assert stats["no_similar"] == 1 and sent == []


async def test_no_consent_or_deleted_gets_nothing(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, "+79995554006")
    pid = await _product(sm, st, "a", 3000)
    await _save(sm, uid, pid, 4000)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(trans_border_consent=False))
    await shop_saved_push.run(sm, redis, now=IN_WINDOW)
    assert sent == []


def test_window_is_by_the_city_clock() -> None:
    # 03:30 UTC: в Новосибирске 10:30 (окно), в Москве 06:30 (рано).
    early = datetime(2026, 10, 6, 3, 30, tzinfo=UTC)
    assert shop_saved_push.local_now("Новосибирск", early).hour in shop_saved_push.WINDOW_HOURS
    assert shop_saved_push.local_now("Москва", early).hour not in shop_saved_push.WINDOW_HOURS
    # Все 31 город знают свой пояс.
    from app.services.geo import SUPPORTED_CITIES

    assert set(SUPPORTED_CITIES) <= set(shop_saved_push.CITY_TZ)


async def _look_world(sm: SM, phone: str) -> int:
    uid, st = await _world(sm, phone)
    async with sm() as s, s.begin():
        if (await s.scalar(select(Category).where(Category.key == "TOPS_JUMPERS"))) is None:
            s.add(
                Category(key="TOPS_JUMPERS", name="Джемперы", base_price_points=9, group_key="TOPS")
            )
    pid = await _product(sm, st, "a", 3000)
    await _save(sm, uid, pid, 3000)
    await _product(sm, st, "top", 2500, title="Джемпер мягкий", category_key="TOPS_JUMPERS")
    return uid


async def test_look_push_skips_a_look_already_taken_to_the_wardrobe(
    sm: SM,
    redis: Redis,
    sent: list[dict[str, Any]],
    mem_storage: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tester 07.10, M-1: унесённый в шкаф образ экран не покажет — пуш вёл бы в пустоту."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    uid = await _look_world(sm, "+79995554011")
    async with sm() as session:
        card = await shop_look_card.build(
            session, mem_storage, user_id=uid, c=None, local_today=IN_WINDOW
        )
    assert card is not None
    await redis.sadd(shop_look_card.applied_key(uid), card.signature)  # type: ignore[misc]

    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW, storage=mem_storage)
    assert stats["look"] == 0 and not [p for p in sent if p["event_type"] == "shop:look"]


async def test_no_look_push_without_the_wardrobe(
    sm: SM,
    redis: Redis,
    sent: list[dict[str, Any]],
    mem_storage: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tester 07.10, M-2: без гардероба `GET /shop/look-card` — 404, экран образа пуст."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", False)
    await _look_world(sm, "+79995554012")
    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW, storage=mem_storage)
    assert stats["look"] == 0


async def test_look_push_when_nothing_got_cheaper(
    sm: SM,
    redis: Redis,
    sent: list[dict[str, Any]],
    mem_storage: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    uid, st = await _world(sm, "+79995554007")
    async with sm() as s, s.begin():
        if (await s.scalar(select(Category).where(Category.key == "TOPS_JUMPERS"))) is None:
            s.add(
                Category(key="TOPS_JUMPERS", name="Джемперы", base_price_points=9, group_key="TOPS")
            )
    pid = await _product(sm, st, "a", 3000)
    await _save(sm, uid, pid, 3000)  # не подешевела
    await _product(sm, st, "top", 2500, title="Джемпер мягкий", category_key="TOPS_JUMPERS")

    stats = await shop_saved_push.run(sm, redis, now=IN_WINDOW, storage=mem_storage)
    assert stats["look"] == 1 and sent[0]["event_type"] == "shop:look"
    # Тот же состав второй раз не присылаем.
    await shop_saved_push.run(sm, redis, now=IN_WINDOW.replace(day=7), storage=mem_storage)
    assert len(sent) == 1
