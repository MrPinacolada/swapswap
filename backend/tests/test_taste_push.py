"""SWAP 2.0, волна 3, шаг 6 (`14-wave3-spec.md` 6.4): пуши о вкусе.

- кому: вкус измерен (мудборд или 9 сердец), согласие, токен; только в будни;
- сохранённое важнее вкуса, за проход — один пуш;
- отбор: «не хочу», смахнутое, сохранённое не проходят; размер и пэкшот обязательны; не повторяется;
- «появилось» не уходит при < 3 новых;
- тексты — константы без названия и цены.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.device_token import DeviceToken
from app.models.enums import ItemSize, ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.new_accent import StyleProfile
from app.models.shop import ShopFavorite, ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.services import push_copy, push_service, shop_saved_push, style_service, taste_push

SM = async_sessionmaker[AsyncSession]
TUESDAY = datetime(2026, 10, 6, 7, 30, tzinfo=UTC)  # 10:30 в Москве
SATURDAY = datetime(2026, 10, 10, 7, 30, tzinfo=UTC)
LENS = {"families": ["BLUE"], "axes": {}, "avoid": ["mini"]}


@pytest.fixture
async def redis() -> Any:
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
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    # Пуши о вкусе — только людям 2.0 (гейт tester 21.10, H-1).
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)
    return calls


async def _world(sm: SM, redis: Redis, phone: str, *, mood: bool = True) -> tuple[int, int]:
    async with sm() as s, s.begin():
        if (await s.scalar(select(Category).where(Category.key == "BOTTOMS_SKIRTS"))) is None:
            s.add(
                Category(
                    key="BOTTOMS_SKIRTS", name="Юбки", base_price_points=9, group_key="BOTTOMS"
                )
            )
        u = User(
            phone=phone,
            city="Москва",
            trans_border_consent=True,
            size_bottom=ItemSize.APPAREL_44.value,
        )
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
        if mood:
            s.add(StyleProfile(user_id=u.id, answers={}, completed_at=datetime.now(UTC)))
        uid, sid = u.id, st.id
    if mood:
        await redis.set(style_service.lens_key(uid), json.dumps(LENS))
    return uid, sid


async def _product(
    sm: SM,
    store: int,
    key: str,
    *,
    color: str = "BLUE",
    old: int | None = 5000,
    price: int = 4000,
    size: ItemSize = ItemSize.APPAREL_44,
    packshot: bool = True,
    fresh: bool = False,
    **feat: Any,
) -> int:
    src = f"https://cdn.example/{key}.jpg"
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store,
            external_key=key,
            title=f"Юбка {key}",
            category_key="BOTTOMS_SKIRTS",
            price=price,
            old_price=old,
            pictures=[src],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            first_seen_at=datetime.now(UTC) - (timedelta(days=2) if fresh else timedelta(days=60)),
            frame_analysis={
                "v": 1,
                "order": [src],
                "confidence": 0.9,
                "frames": {src: {"packshot_fit": 3 if packshot else 0, "tryon_fit": 1}},
            },
        )
        s.add(p)
        await s.flush()
        s.add(ShopSku(product_id=p.id, external_id=f"{key}-1", size_label="44", size=size, stock=2))
        s.add(ShopProductFeatures(product_id=p.id, store_id=store, feed_color=color, **feat))
        return p.id


def test_texts_are_constants_without_names_or_prices() -> None:
    for key in (taste_push.TASTE_DROP, taste_push.TASTE_NEW):
        c = push_copy.copy_for(key)
        text = f"{c.title} {c.body}"
        assert not re.search(r"\d|₽|руб|Реклама|сосед|рядом", text), text


async def test_drop_picks_her_style_and_skips_avoid_swiped_saved(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, redis, "+79995557001")
    good = await _product(sm, st, "good")
    await _product(sm, st, "mini", text_length="SHORT")  # «не хочу»
    swiped = await _product(sm, st, "swiped")
    saved = await _product(sm, st, "saved", old=None)  # сохранённое без скидки — не повод
    await _product(sm, st, "red", color="RED")  # мимо профиля
    await _product(sm, st, "other-size", size=ItemSize.APPAREL_48)
    await _product(sm, st, "no-packshot", packshot=False)
    await _product(sm, st, "small-drop", price=4500)  # −10 % — мало
    async with sm() as s, s.begin():
        s.add(ShopSwipeLeft(user_id=uid, product_id=swiped, until=TUESDAY + timedelta(days=30)))
        s.add(ShopFavorite(user_id=uid, product_id=saved, saved_price=4000))

    stats = await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert stats.get("taste_drop") == 1
    assert [(c["event_type"], c["entity_id"]) for c in sent] == [(taste_push.TASTE_DROP, good)]
    # Неделю — тишина о скидках; «появилось» не уходит: новых нет.
    await shop_saved_push.run(sm, redis, now=TUESDAY + timedelta(days=1))
    assert len(sent) == 1


async def test_new_needs_three_fresh_and_only_on_weekdays(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, redis, "+79995557002")
    for i in range(2):
        await _product(sm, st, f"n{i}", old=None, fresh=True)
    await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert sent == []  # двух мало
    await _product(sm, st, "n2", old=None, fresh=True)
    await shop_saved_push.run(sm, redis, now=SATURDAY)
    assert sent == []  # выходные
    await shop_saved_push.run(sm, redis, now=TUESDAY + timedelta(days=7))
    assert [c["event_type"] for c in sent] == [taste_push.TASTE_NEW]
    assert uid


async def test_saved_drop_wins_over_taste(sm: SM, redis: Redis, sent: list[dict[str, Any]]) -> None:
    uid, st = await _world(sm, redis, "+79995557003")
    await _product(sm, st, "taste")
    mine = await _product(sm, st, "mine", old=None, price=3000)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=mine, saved_price=4000))
    await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert [c["event_type"] for c in sent] == ["shop:price_drop"]  # один за проход


async def test_unmeasured_taste_gets_nothing(
    sm: SM, redis: Redis, sent: list[dict[str, Any]]
) -> None:
    uid, st = await _world(sm, redis, "+79995557004", mood=False)
    first = await _product(sm, st, "a")
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=first, saved_price=5000))
    await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert [c["event_type"] for c in sent] != [taste_push.TASTE_DROP]
    async with sm() as s:
        assert not await taste_push.measured(s, uid)
    async with sm() as s, s.begin():
        for i in range(8):
            pid = await _product(sm, st, f"h{i}", old=None)
            s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=4000))
    async with sm() as s:
        assert await taste_push.measured(s, uid)  # девятое сердце


async def test_switch_turns_it_off(
    sm: SM, redis: Redis, sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _world(sm, redis, "+79995557005")
    monkeypatch.setattr(get_settings(), "taste_push_enabled", False)
    _uid, st = await _world(sm, redis, "+79995557006")
    await _product(sm, st, "x")
    await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert sent == []


async def test_people_outside_2_0_get_no_taste_push(
    sm: SM, redis: Redis, sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт tester 21.10 (H-1): бэк выкатят до релиза 2.0 — людям 1.x «в твоём стиле» не слать."""
    monkeypatch.setattr(get_settings(), "new_accent_enabled", False)
    _uid, st = await _world(sm, redis, "+79995557007")
    await _product(sm, st, "y")
    await shop_saved_push.run(sm, redis, now=TUESDAY)
    assert [c["event_type"] for c in sent if c["event_type"].startswith("shop:taste")] == []
