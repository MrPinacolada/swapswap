"""Движок живого профиля (план ленты 25.09, Ф2, волна C, пакет C1): внимание, подложка
`user_feature_taste`, живая свёртка, серверный лог выдачи, холдаут, ретеншн. Тесты — на ЭФФЕКТ:
что меняется в скоре кандидата / в строке журнала, а не «не падает».

Сценарии обучения целиком (10 из плана) — в `test_feed_learning_effect.py`."""

# ruff: noqa: F401, F811 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers

from __future__ import annotations

import math
import os
import statistics
import time
from datetime import timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import (
    DealStatus,
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    ShopInteractionOutcome,
    TasteLane,
)
from app.models.item import Item
from app.models.item_interaction import POSITION_COLUMNS as ITEM_POS
from app.models.item_interaction import ItemInteraction
from app.models.shop_interaction import POSITION_COLUMNS as SHOP_POS
from app.models.shop_interaction import ShopInteraction
from app.models.user import User
from app.models.user_feature_taste import UserFeatureTaste
from app.services import feed_log, feed_profile
from app.services.feed_profile import DwellRef, Ev, RewardCtx
from app.services.storage import MemoryStorageProvider
from app.workers import feed_signals, retention
from tests.feed_profile_helpers import (
    DRESS,
    KIDS,
    SKIRT,
    SM,
    darom,
    engine_on,
    now,
    profile,
    r,
    score,
    seed_categories,
    shop,
    user,
)
from tests.test_shop_wardrobe import _product as _w_product
from tests.test_shop_wardrobe import _store as _w_store

LN = math.log
H = timedelta(hours=1)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _ev(**kw: object) -> Ev:
    base: dict[str, object] = {
        "uid": 1,
        "src": "darom",
        "kind": "SKIP",
        "pair": 1,
        "ts": now(),
        "cat": "DRESSES_DRESSES",
        "grp": "DRESSES",
    }
    base.update(kw)
    return Ev(**base)  # type: ignore[arg-type]


def _ref(med: float = 2500.0, p75: float = 5000.0) -> DwellRef:
    return feed_profile.dwell_ref(None, (LN(med), LN(p75)), get_settings())


# ── Внимание: компоненты, конъюнкция быстрого скипа, тап-бот, нормировка ──────────────────────


def test_attention_components_have_their_own_weights() -> None:
    """Факторно (BA): каждая из четырёх компонент даёт ровно свой вес 0,4 / 0,25 / 0,2 / 0,15."""
    s, ref = get_settings(), _ref()
    # dwell ровно на медиане = перцентиль 0,5 → 0,4 · 0,5
    assert feed_profile.attention(_ev(dwell=2500), ref, s) == pytest.approx(0.2)
    assert feed_profile.attention(_ev(photos=2), ref, s) == pytest.approx(0.25)
    assert feed_profile.attention(_ev(photos=1), ref, s) == pytest.approx(0.0)
    assert feed_profile.attention(_ev(zoomed=True), ref, s) == pytest.approx(0.2)
    assert feed_profile.attention(_ev(info=True), ref, s) == pytest.approx(0.15)
    # Старый клиент без телеметрии — внимание неизвестно, а не ноль.
    assert feed_profile.attention(_ev(), ref, s) is None
    full = feed_profile.attention(_ev(dwell=20_000, photos=3, zoomed=True, info=True), ref, s)
    assert full is not None and full > 0.9


def test_tap_bot_zoom_and_info_do_not_count_at_instant_dwell() -> None:
    s, ref = get_settings(), _ref()
    bot = feed_profile.attention(_ev(dwell=50, zoomed=True, info=True), ref, s)
    only_dwell = feed_profile.attention(_ev(dwell=50), ref, s)
    assert bot == pytest.approx(only_dwell)
    # Выше порогов — засчитываются.
    real = feed_profile.attention(_ev(dwell=600, zoomed=True, info=True), ref, s)
    assert real == pytest.approx(feed_profile.attention(_ev(dwell=600), ref, s) + 0.35)  # type: ignore[operator]


def _ctx(on: bool = True, ref: DwellRef | None = None) -> RewardCtx:
    return RewardCtx(
        s=get_settings(),
        refs={TasteLane.ADULT: ref or _ref()},
        attention_on={"darom": on, "shop": on},
    )


def test_fast_skip_is_a_conjunction_of_low_attention_and_short_dwell() -> None:
    """BA: быстрый скип — ТОЛЬКО a < 0,2 И dwell < 1,2 с. a < 0,2 при dwell ≥ 1,2 с — это не
    быстрый скип, а внимательный с y = 0,25·a."""
    fast = feed_profile.pair_decision([_ev(dwell=800)], _ctx())
    assert fast is not None and (fast.w, fast.y) == (pytest.approx(1.5), 0.0)
    slow_low = feed_profile.pair_decision([_ev(dwell=1500)], _ctx())
    a = feed_profile.attention(_ev(dwell=1500), _ref(), get_settings())
    assert a is not None and a < 0.2
    assert slow_low is not None and slow_low.w == pytest.approx(1.0)
    assert slow_low.y == pytest.approx(0.25 * a)
    # Короткий dwell, но зум — внимание ≥ 0,2: тоже не быстрый скип.
    zoomed = feed_profile.pair_decision([_ev(dwell=800, zoomed=True)], _ctx())
    assert zoomed is not None and zoomed.w == pytest.approx(1.0) and zoomed.y > 0


def test_shop_info_counts_without_dwell_gate_and_blocks_fast_skip() -> None:
    """Гейт 25.09: в Shop время экрана товара в dwell не входит, поэтому `info_opened` там
    засчитывается при любом dwell, и скип с прочитанным описанием не бывает быстрым. В Даром
    порог тап-бота остаётся (там второй экран внутри карточки)."""
    s, ref = get_settings(), _ref()
    shop_ev = _ev(src="shop", dwell=300, info=True)
    darom_ev = _ev(dwell=300, info=True)
    assert feed_profile.attention(shop_ev, ref, s) == pytest.approx(
        feed_profile.attention(_ev(src="shop", dwell=300), ref, s) + 0.15  # type: ignore[operator]
    )
    assert feed_profile.attention(darom_ev, ref, s) == pytest.approx(
        feed_profile.attention(_ev(dwell=300), ref, s)
    )
    for dwell in (300, 600, 1000):
        d = feed_profile.pair_decision([_ev(src="shop", dwell=dwell, info=True)], _ctx())
        assert d is not None and d.w == pytest.approx(1.0 * get_settings().shop_action_scale)
        assert d.y > 0
    # Без описания — быстрый скип, как и был.
    fast = feed_profile.pair_decision([_ev(src="shop", dwell=600)], _ctx())
    assert fast is not None
    assert fast.w == pytest.approx(1.5 * get_settings().shop_action_scale)
    # Даром: засчитанный второй экран (dwell ≥ 400) тоже снимает «быстрый».
    d = feed_profile.pair_decision([_ev(dwell=500, info=True)], _ctx())
    assert d is not None and d.w == pytest.approx(1.0)


def test_attention_off_gives_plain_rewards() -> None:
    skip = feed_profile.pair_decision([_ev(dwell=300)], _ctx(on=False))
    like = feed_profile.pair_decision(
        [_ev(kind="FAVORITE", dwell=9000, zoomed=True, photos=3)], _ctx(on=False)
    )
    assert skip is not None and (skip.w, skip.y) == (1.0, 0.0)
    assert like is not None and (like.w, like.y) == (1.0, 1.0)


def test_like_after_zoom_weighs_more_than_blind_like() -> None:
    blind = feed_profile.pair_decision([_ev(kind="FAVORITE")], _ctx())
    zoom = feed_profile.pair_decision([_ev(kind="FAVORITE", dwell=6000, zoomed=True)], _ctx())
    assert blind is not None and zoom is not None
    assert blind.w == pytest.approx(1.0)
    assert zoom.w > 1.1 and zoom.w <= 1.3


def test_phone_left_on_the_table_is_clipped() -> None:
    s, ref = get_settings(), _ref()
    assert feed_profile.attention(_ev(dwell=300_000), ref, s) == pytest.approx(
        feed_profile.attention(_ev(dwell=20_000), ref, s)
    )


def test_same_percentile_same_attention_for_slow_and_fast_viewer() -> None:
    s = get_settings()
    fast_viewer, slow_viewer = _ref(1000, 2000), _ref(4000, 8000)
    a_fast = feed_profile.attention(_ev(dwell=1500), fast_viewer, s)
    a_slow = feed_profile.attention(_ev(dwell=6000), slow_viewer, s)
    assert a_fast == pytest.approx(a_slow)


def test_dwell_norm_blends_with_population_until_30_own_decisions() -> None:
    """BA: переход 30…200 задан явно — до 30 своих замеров линейное смешивание с популяцией,
    от 30 только своё."""
    s = get_settings()
    own, pop = (LN(1000), LN(2000)), (LN(4000), LN(8000))
    at = {n: feed_profile.dwell_ref((*own, n), pop, s).ln_med for n in (0, 15, 30, 200)}
    assert at[0] == pytest.approx(pop[0])
    assert at[15] == pytest.approx((own[0] + pop[0]) / 2)
    assert at[30] == pytest.approx(own[0]) and at[200] == pytest.approx(own[0])


def test_dwell_norm_is_per_lane() -> None:
    """Файрвол (BA): долгий просмотр детского не сдвигает норму взрослой линии."""
    s = get_settings()
    t = now()
    evs = [_ev(pair=i, ts=t - timedelta(minutes=i), dwell=1000) for i in range(40)] + [
        _ev(pair=100 + i, ts=t - timedelta(minutes=i), dwell=15_000, cat="KIDS_CLOTHES", grp="KIDS")
        for i in range(80)
    ]
    lanes = feed_profile.build_baseline(evs, as_of=t, s=s, pop=feed_profile.PopStats())
    adult, kids = lanes[TasteLane.ADULT].dwell, lanes[TasteLane.KIDS_DAROM].dwell
    assert adult is not None and kids is not None
    assert adult[0] == pytest.approx(LN(1000)) and adult[2] == 40
    assert kids[0] == pytest.approx(LN(15_000))


# ── Живой профиль: выключатели, файрвол линий, снятое сердце, уходы, латентность ──────────────


async def test_master_flag_off_gives_empty_profile(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001001")
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=now(), n=6)
    assert score(await profile(sm, r, uid), DRESS) > 5  # включено — профиль есть
    monkeypatch.setattr(engine_on, "feed_signals_enabled", False)
    off = await profile(sm, r, uid)
    assert not off.enabled and score(off, DRESS) == 0.0
    # Флаг ленты Даром off — тоже пусто, а Shop со своим флагом живёт.
    monkeypatch.setattr(engine_on, "feed_signals_enabled", True)
    monkeypatch.setattr(engine_on, "feed_profile_v2", "off")
    assert score(await profile(sm, r, uid), DRESS) == 0.0
    assert score(await profile(sm, r, uid, surface="shop"), DRESS) > 5


async def test_ten_kids_likes_do_not_move_adult(sm: SM, r: Redis, engine_on: Settings) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001002")
    t = now() - timedelta(hours=1)
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=3)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=5)
    at = now() + timedelta(minutes=1)
    before = await profile(sm, r, uid, at=at)
    await darom(sm, uid, "KIDS_CLOTHES", InteractionOutcome.FAVORITE, at=now(), n=10)
    after = await profile(sm, r, uid, at=at)
    for cand in (DRESS, SKIRT, KIDS):
        assert score(after, cand) == score(before, cand)
    kids = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    assert score(kids, KIDS) > 2  # детская линия учится сама (база линии — её собственная доля)


async def test_unhearted_product_leaves_no_plus(
    sm: SM, r: Redis, engine_on: Settings, mem_storage: MemoryStorageProvider
) -> None:
    """Снятое сердце снимает решение пары целиком — и ночью, и в живой дельте."""
    await seed_categories(sm)
    store = await _w_store(sm)
    pid = await _w_product(sm, mem_storage, store)
    uid = await user(sm, "+79990001003")
    t = now() - timedelta(days=2)
    await shop(sm, uid, "DRESSES_DRESSES", ShopInteractionOutcome.HEART, at=t, product_id=pid)
    # Своя база: остальное она пролистывает (иначе единственное сердце — это и есть её норма).
    await shop(sm, uid, "BOTTOMS_SKIRTS", ShopInteractionOutcome.SKIP, at=t, n=5)
    await feed_signals.recompute_feature_taste(
        sm, r, settings=engine_on, now=now() - timedelta(hours=1)
    )
    hearted = await profile(sm, r, uid, surface="shop")
    assert score(hearted, DRESS) > 1
    await shop(sm, uid, "DRESSES_DRESSES", ShopInteractionOutcome.UNHEART, at=now(), product_id=pid)
    live = await profile(sm, r, uid, surface="shop")
    assert score(live, DRESS) <= 0.0
    await feed_signals.recompute_feature_taste(
        sm, r, settings=engine_on, now=now() + timedelta(minutes=2)
    )
    feed_profile.reset_caches()
    night = await profile(sm, r, uid, surface="shop")
    assert score(night, DRESS) <= 0.0
    async with sm() as s:
        p_sum = await s.scalar(
            select(func.coalesce(func.sum(UserFeatureTaste.p), 0.0)).where(
                UserFeatureTaste.user_id == uid, UserFeatureTaste.feature.like("atom%")
            )
        )
    assert p_sum == 0.0


async def test_out_counter_feeds_the_live_profile(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Уход в магазин — только эфемерный счётчик без product_id; живой профиль его читает, когда
    счётчик включён (по умолчанию включён, описан в Цели 12 — legal-гейт 25.09)."""
    monkeypatch.setattr(engine_on, "shop_out_counter_enabled", True)
    await seed_categories(sm)
    uid = await user(sm, "+79990001004")
    assert score(await profile(sm, r, uid, surface="shop"), DRESS) == 0.0
    await r.hset(f"feed:shop:out:{uid}", "ADULT|DRESSES_DRESSES||", 2)  # type: ignore[misc]
    prof = await profile(sm, r, uid, surface="shop")
    assert score(prof, DRESS) > 3
    assert prof.lift_sess[("atom", "DRESSES_DRESSES")] > 0
    # Детская линия чужой уход не видит.
    assert score(await profile(sm, r, uid, lane=TasteLane.KIDS_SHOP, surface="shop"), KIDS) == 0.0
    # Выключен — счётчик не читается (и не пишется, см. test_shop_interactions).
    monkeypatch.setattr(engine_on, "shop_out_counter_enabled", False)
    assert score(await profile(sm, r, uid, surface="shop"), DRESS) == 0.0


# ── Пары с настоящей вещью: история до водяного знака + решение после ─────────────────────────


async def _dress_items(sm: SM, n: int) -> tuple[int, list[int]]:
    """Отдающая и n платьев (настоящие item_id: пара склеивает журнал, сделку и шкаф)."""
    async with sm() as s, s.begin():
        giver = User(phone="+79990001900", district="Москва", city="Москва")
        s.add(giver)
        await s.flush()
        cat_id = await s.scalar(select(Category.id).where(Category.key == "DRESSES_DRESSES"))
        ids = []
        for _ in range(n):
            it = Item(
                owner_id=giver.id,
                category_id=cat_id,
                status=ItemStatus.ACTIVE,
                condition=ItemCondition.GOOD,
                price_points=7,
                photos=["items/x.jpg"],
                title="Платье",
                district="Москва",
            )
            s.add(it)
            await s.flush()
            ids.append(it.id)
        return giver.id, ids


async def _deal(sm: SM, *, item_id: int, giver: int, receiver: int, **kw: object) -> None:
    async with sm() as s, s.begin():
        created = kw.pop("created_at", None)
        d = Deal(item_id=item_id, giver_id=giver, receiver_id=receiver, **kw)
        if created is not None:
            d.created_at = created  # type: ignore[assignment]
        s.add(d)


async def test_unfavorite_after_night_removes_the_plus(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Лайк настоящей вещи до ночи (его строка старше сессии и в живую свёртку сама не попадает),
    снятие после ночи: история пары подтягивается по «тронутой» вещи, плюс уходит сразу — и
    совпадает с тем, что даст следующая ночь."""
    monkeypatch.setattr(engine_on, "taste_base_prior_n", 0.0)
    await seed_categories(sm)
    _giver, items = await _dress_items(sm, 3)
    uid = await user(sm, "+79990001901")
    t = now() - timedelta(days=3)
    for iid in items:
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, item_id=iid)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=9)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.FAVORITE, at=t, n=1)
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now() - 2 * H)
    feed_profile.reset_caches()
    liked = score(await profile(sm, r, uid), DRESS)
    assert liked > 5
    for iid in items:
        await darom(
            sm, uid, "DRESSES_DRESSES", InteractionOutcome.UNFAVORITE, at=now() - H, item_id=iid
        )
    at = now() + timedelta(minutes=1)
    live = await profile(sm, r, uid, at=at)
    assert score(live, DRESS) <= 0.0
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now())
    feed_profile.reset_caches()
    night = await profile(sm, r, uid, at=at)
    assert math.isclose(score(night, DRESS), score(live, DRESS), abs_tol=1e-9)
    assert math.isclose(night.n_lane, live.n_lane, rel_tol=1e-9)


async def test_request_across_the_night_is_counted_once(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Лайк до ночи, «Хочу забрать» после: решение пары растёт с лайка (1) до заявки (3), лайк не
    остаётся вторым решением. Следующая ночь даёт то же самое."""
    monkeypatch.setattr(engine_on, "taste_base_prior_n", 0.0)
    await seed_categories(sm)
    giver, items = await _dress_items(sm, 1)
    uid = await user(sm, "+79990001902")
    t = now() - timedelta(days=3)
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, item_id=items[0])
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=6)
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now() - 2 * H)
    feed_profile.reset_caches()
    at = now() + timedelta(minutes=1)
    before = await profile(sm, r, uid, at=at)
    await _deal(sm, item_id=items[0], giver=giver, receiver=uid, created_at=now() - H)
    live = await profile(sm, r, uid, at=at)
    assert score(live, DRESS) > score(before, DRESS)
    # Одна пара — одно решение: n линии не вырос на целое решение (лайк заменён заявкой, а не
    # добавлен к ней); прибавка — только разница затухания между лайком 3 дня назад и заявкой.
    assert 0.0 <= live.n_lane - before.n_lane < 0.1
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now())
    feed_profile.reset_caches()
    night = await profile(sm, r, uid, at=at)
    assert math.isclose(score(night, DRESS), score(live, DRESS), abs_tol=1e-9)


async def test_withdrawn_request_is_not_a_minus_but_cancel_after_agreed_is(
    sm: SM, r: Redis, engine_on: Settings
) -> None:
    """Отзыв заявки на REQUESTED (в том числе «Отменить» на корешке, D-133) — не метка: пара
    остаётся на позитивной стадии. Отказ получательницы после AGREED — сторно (вес 2, исход 0)."""
    await seed_categories(sm)
    giver, items = await _dress_items(sm, 2)
    res = {}
    for phone, iid, accepted in (("+79990001903", items[0], None), ("+79990001904", items[1], 1)):
        uid = await user(sm, phone)
        t = now() - timedelta(days=1)
        await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=6)
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, item_id=iid)
        await _deal(
            sm,
            item_id=iid,
            giver=giver,
            receiver=uid,
            status=DealStatus.CANCELLED,
            cancelled_by=uid,
            cancelled_at=now() - H,
            accepted_at=(now() - 2 * H) if accepted else None,
            created_at=now() - 3 * H,
        )
        res[phone] = score(await profile(sm, r, uid), DRESS)
    withdrawn, cancelled = res.values()
    assert withdrawn > 0, res
    assert cancelled < 0 < withdrawn, res


async def test_live_events_query_equals_events_stmt(sm: SM, engine_on: Settings) -> None:
    """Волна D (задержка): живая свёртка читает события через шаблон с параметрами, собранный
    один раз на форму. Он обязан отдавать ровно те же события, что и `events_stmt` — по всем
    линиям, с верхней границей и без, с водяным знаком и без, и только своего человека."""
    await seed_categories(sm)
    uid = await user(sm, "+79990001077")
    other = await user(sm, "+79990001078")
    t0 = now()
    for who in (uid, other):
        await darom(
            sm, who, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t0 - timedelta(days=3)
        )
        await darom(
            sm, who, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t0 - timedelta(hours=2), n=3
        )
        await darom(
            sm, who, "KIDS_CLOTHES", InteractionOutcome.FAVORITE, at=t0 - timedelta(hours=1)
        )
        await shop(
            sm,
            who,
            "DRESSES_DRESSES",
            ShopInteractionOutcome.HEART,
            at=t0 - timedelta(minutes=30),
        )
        await shop(
            sm,
            who,
            "DRESSES_DRESSES",
            ShopInteractionOutcome.SKIP,
            at=t0 - timedelta(days=5),
        )
        await shop(
            sm,
            who,
            "KIDS_CLOTHES",
            ShopInteractionOutcome.SKIP,
            at=t0 - timedelta(minutes=10),
            lane="KIDS_SHOP",
        )

    def key(e: Ev) -> tuple[object, ...]:
        return (e.uid, e.src, e.kind, e.pair, e.ts, e.cat, e.lane)

    lo = t0 - timedelta(days=90)
    seen = 0
    for lane in TasteLane:
        for hi in (None, t0 - timedelta(minutes=20)):
            for since in (None, t0 - timedelta(hours=6)):
                async with sm() as s:
                    old = await feed_profile.load_events(
                        s,
                        feed_profile.events_stmt(
                            uids=[uid], lanes=[lane], lo=lo, hi=hi, touched_since=since
                        ),
                    )
                    new = await feed_profile.load_events(
                        s,
                        *feed_profile.live_events_query(
                            user_id=uid, lane=lane, lo=lo, hi=hi, touched_since=since
                        ),
                    )
                assert sorted(map(key, new)) == sorted(map(key, old)), (lane, hi, since)
                assert all(e.uid == uid for e in new), (lane, hi, since)
                seen += len(new)
    assert seen > 20, seen


async def test_live_aggregate_is_fast(sm: SM, r: Redis, engine_on: Settings) -> None:
    """Приёмка Ф2: SQL-агрегат живой свёртки ≤ 5 мс p95. Синтетика: 3 000 решений за 80 дней в
    подложке (ночь посчитана), 150 после водяного знака — обычная сессия."""
    await seed_categories(sm)
    uid = await user(sm, "+79990001005")
    t0 = now()
    cats = ["DRESSES_DRESSES", "BOTTOMS_SKIRTS", "TOPS_TSHIRTS", "OUTERWEAR_COATS"]
    async with sm() as s, s.begin():
        for k in range(3000):
            row = ItemInteraction(
                user_id=uid,
                category_key=cats[k % 4],
                group_key=cats[k % 4].split("_")[0],
                outcome=InteractionOutcome.FAVORITE if k % 3 == 0 else InteractionOutcome.SKIP,
                dwell_ms=1000 + k % 5000,
            )
            row.created_at = t0 - timedelta(days=80) + timedelta(minutes=38 * k)
            s.add(row)
    await feed_signals.recompute_feature_taste(
        sm, r, settings=engine_on, now=t0 - timedelta(hours=2)
    )
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=t0 - timedelta(minutes=20), n=150
    )
    async with sm() as s:
        await s.execute(select(1))
        base = await s.scalar(select(func.max(UserFeatureTaste.as_of)))
        assert base is not None
        stmt = feed_profile.events_stmt(
            uids=[uid],
            lanes=[TasteLane.ADULT],
            lo=base - timedelta(days=90),
            touched_since=min(base, t0 - timedelta(hours=6)),
        )
        timings: list[float] = []
        for _ in range(40):
            t = time.perf_counter()
            evs = await feed_profile.load_events(s, stmt)
            timings.append((time.perf_counter() - t) * 1000)
    assert len(evs) >= 150
    p95 = statistics.quantiles(timings, n=20)[-1]
    print(f"live aggregate p95={p95:.2f} ms, rows={len(evs)}")
    # Бюджет приёмки 5 мс — стенд или ручной бенч (`FEED_BENCH=1`): в полном прогоне на
    # загруженной машине абсолютное время плавает, и тест ронял бы preflight случайно (25.09).
    # В обычном прогоне — грубый потолок: ловит настоящую регрессию (полный скан, N+1), не шум.
    budget = 5.0 if os.environ.get("FEED_BENCH") else 50.0
    assert p95 <= budget, f"p95 {p95:.2f} мс при бюджете {budget} мс"


# ── Ночь: идемпотентность, мастер-флаг, удалённые ─────────────────────────────────────────────


async def _rows(sm: SM) -> set[tuple[object, ...]]:
    async with sm() as s:
        rows = (await s.execute(select(UserFeatureTaste))).scalars().all()
        return {
            (
                x.user_id,
                x.lane,
                x.feature,
                x.value,
                x.season,
                round(x.p, 9),
                round(x.e, 9),
                round(x.n, 9),
            )
            for x in rows
        }


async def test_nightly_is_idempotent_and_drops_deleted_accounts(
    sm: SM, r: Redis, engine_on: Settings
) -> None:
    await seed_categories(sm)
    a = await user(sm, "+79990001006")
    b = await user(sm, "+79990001007")
    t = now() - timedelta(days=1)
    for uid in (a, b):
        await darom(
            sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=3, dwell_ms=3000
        )
        await shop(sm, uid, "BOTTOMS_SKIRTS", ShopInteractionOutcome.SKIP, at=t, n=2)
    at = now()
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=at, full=True)
    first = await _rows(sm)
    assert {u for u, *_ in first} == {a, b}
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=at, full=True)
    assert await _rows(sm) == first
    # Удалённый аккаунт — первым шагом ночи, без grace.
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == b).values(deleted_at=now()))
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=at)
    assert {u for u, *_ in await _rows(sm)} == {a}


async def test_nightly_writes_nothing_with_master_flag_off(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001008")
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=now() - timedelta(hours=2), n=3
    )
    monkeypatch.setattr(engine_on, "feed_signals_enabled", False)
    monkeypatch.setattr("app.workers.feed_signals.SessionFactory", sm)
    monkeypatch.setattr("app.workers.feed_signals.redis", r)
    out = await feed_signals.recompute_taste_profiles({})
    assert out["profile_rows"] == 0
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserFeatureTaste)) == 0
    monkeypatch.setattr(engine_on, "feed_signals_enabled", True)
    out = await feed_signals.recompute_taste_profiles({})
    assert out["profile_rows"] > 0


async def test_incremental_night_only_touches_people_with_new_events(
    sm: SM, r: Redis, engine_on: Settings
) -> None:
    await seed_categories(sm)
    a = await user(sm, "+79990001009")
    b = await user(sm, "+79990001010")
    t = now() - timedelta(days=2)
    for uid in (a, b):
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=2)
    night1 = now() - timedelta(days=1)
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=night1, full=True)
    await darom(sm, a, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=now() - timedelta(hours=3))
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now(), full=False)
    async with sm() as s:
        as_of = dict(
            (
                await s.execute(
                    select(UserFeatureTaste.user_id, func.max(UserFeatureTaste.as_of)).group_by(
                        UserFeatureTaste.user_id
                    )
                )
            ).all()
        )
    assert as_of[a] > as_of[b]  # b не трогали: событий после прошлого прогона нет


async def test_deleted_user_taste_is_drained_by_retention(
    sm: SM, r: Redis, engine_on: Settings
) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001011")
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=now() - timedelta(hours=2)
    )
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now())
    async with sm() as s, s.begin():
        await s.execute(
            update(User).where(User.id == uid).values(deleted_at=now() - timedelta(days=40))
        )
    await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30)
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserFeatureTaste)) == 0


# ── Холдаут ──────────────────────────────────────────────────────────────────────────────────


def test_holdout_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    assert s.feed_holdout_pct == 0  # решение владельца: маршрутизация есть, доля 0 до волны B
    assert {
        feed_log.variant_for(u, lane=TasteLane.ADULT, service=False, s=s) for u in range(500)
    } == {"v2"}
    monkeypatch.setattr(s, "feed_holdout_pct", 10)
    arms = [feed_log.variant_for(u, lane=TasteLane.ADULT, service=False, s=s) for u in range(4000)]
    share = arms.count("v1") / len(arms)
    assert 0.07 < share < 0.13
    # Детерминизм: плечо человека не прыгает между запросами.
    assert arms == [
        feed_log.variant_for(u, lane=TasteLane.ADULT, service=False, s=s) for u in range(4000)
    ]
    # Служебные — вне эксперимента, в Kids холдаута нет.
    assert feed_log.variant_for(1, lane=TasteLane.ADULT, service=True, s=s) == "excl"
    holdout_uid = arms.index("v1")
    for lane in (TasteLane.KIDS_DAROM, TasteLane.KIDS_SHOP):
        assert feed_log.variant_for(holdout_uid, lane=lane, service=False, s=s) == "v2"
    # Холдаут не читает живой профиль даже при on.
    monkeypatch.setattr(s, "feed_signals_enabled", True)
    monkeypatch.setattr(s, "feed_profile_v2", "on")
    assert feed_log.uses_live_profile("darom", "v2", s)
    assert not feed_log.uses_live_profile("darom", "v1", s)


# ── Серверный лог выдачи ─────────────────────────────────────────────────────────────────────


async def _deck_catalog(sm: SM, n: int) -> tuple[int, list[int]]:
    async with sm() as s, s.begin():
        owner = User(phone="+79990002000", district="Москва", city="Москва")
        s.add(owner)
        await s.flush()
        cat = Category(
            key="DRESSES_DRESSES", name="Платья", base_price_points=6, group_key="DRESSES"
        )
        s.add(cat)
        await s.flush()
        ids = []
        for k in range(n):
            it = Item(
                owner_id=owner.id,
                category_id=cat.id,
                status=ItemStatus.ACTIVE,
                condition=ItemCondition.GOOD,
                price_points=7,
                photos=["items/x.jpg"],
                title="Вещь",
                district="Москва",
            )
            s.add(it)
            await s.flush()
            it.feed_score = 100.0 - k
            it.impressions = 10
            ids.append(it.id)
        return owner.id, ids


async def test_darom_decision_row_carries_the_serve_log(
    api: httpx.AsyncClient, sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "feed_signals_enabled", True)
    monkeypatch.setattr(s, "feed_deck_enabled", True)
    monkeypatch.setattr(s, "feed_explore_epsilon", 0.0)
    _owner, _ids = await _deck_catalog(sm, 30)
    async with sm() as ss, ss.begin():
        viewer = User(phone="+79990002001", district="Москва", city="Москва")
        ss.add(viewer)
        await ss.flush()
        ss.add(DeviceToken(user_id=viewer.id, token="t-1", platform="fcm", app_version="0.1.3"))
        vid = viewer.id
    h = _auth(vid)
    page1 = [it["id"] for it in (await api.get("/items/feed?limit=10", headers=h)).json()]
    assert len(page1) == 10
    resp = await api.post(
        "/swipes/left", headers=h, json={"item_id": page1[3], "dwell_ms": 900, "info_opened": True}
    )
    assert resp.status_code == 204
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=10&cursor={page1[-1]}", headers=h)).json()
    ]
    await api.post("/swipes/right", headers=h, json={"item_id": page2[0]})
    async with sm() as ss:
        rows = list(
            await ss.scalars(
                select(ItemInteraction)
                .where(ItemInteraction.user_id == vid)
                .order_by(ItemInteraction.id)
            )
        )
    first, second = rows
    assert (first.page_seq, second.page_seq) == (1, 2)
    assert first.info_opened is True and first.dwell_ms == 900
    for row in rows:
        assert (row.variant, row.lane, row.client_version) == ("v2", "ADULT", "0.1.3")
        assert row.policy_version == f"darom-v1-{s.feed_policy_rev}"
        assert row.explore is False and row.explore_propensity is None
    # Новая сборка колоды (полная перезагрузка) — счёт страниц заново.
    page1b = [it["id"] for it in (await api.get("/items/feed?limit=10", headers=h)).json()]
    await api.post("/swipes/left", headers=h, json={"item_id": page1b[0]})
    async with sm() as ss:
        last = await ss.scalar(
            select(ItemInteraction.page_seq)
            .where(ItemInteraction.user_id == vid)
            .order_by(ItemInteraction.id.desc())
            .limit(1)
        )
    assert last == 1


async def test_shop_decision_row_carries_the_serve_log(
    api: httpx.AsyncClient, sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_shop_api import _seed_shop
    from tests.test_shop_api import _user as _shop_user

    s = get_settings()
    monkeypatch.setattr(s, "feed_signals_enabled", True)
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    ids = await _seed_shop(sm)
    uid = await _shop_user(sm, "+79990002002")
    h = _auth(uid)
    page = (await api.get("/shop/feed?limit=20", headers=h)).json()["items"]
    assert page
    pos = min(2, len(page) - 1)
    target = page[pos]
    resp = await api.post(
        f"/shop/products/{target['id']}/skip",
        headers=h,
        json={"dwell_ms": 700, "info_opened": False, "photo_views": 1, "zoomed": False},
    )
    assert resp.status_code == 204
    async with sm() as ss:
        row = await ss.scalar(select(ShopInteraction).where(ShopInteraction.user_id == uid))
    assert row is not None
    assert (row.page_seq, row.deck_position) == (1, pos)
    assert row.info_opened is False
    assert row.explore is target["explore"]
    # Shop выкатывается с живым профилем (SHOP_PROFILE_V2=on по умолчанию, Ф2b): формула v2.
    assert row.variant == "v2" and row.policy_version == f"shop-v2-{s.feed_policy_rev}"
    assert row.price_band is not None
    if row.explore:
        assert row.explore_propensity is not None and 0 < row.explore_propensity <= 1
    else:
        assert row.explore_propensity is None
    _ = ids


# ── Ретеншн: весь лог выдачи живёт 14 дней, строка — 90 ──────────────────────────────────────


async def test_serve_log_fields_are_nulled_after_14_days(sm: SM) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001012")
    old = now() - timedelta(days=15)
    log = {
        "position": 1,
        "session_seq": 3,
        "explore": True,
        "deck_position": 7,
        "page_seq": 2,
        "explore_propensity": 0.1,
        "variant": "v2",
        "policy_version": "darom-v1-2609",
        "client_version": "0.1.3",
        "cold_start_variant": "cold",
    }
    await darom(
        sm,
        uid,
        "DRESSES_DRESSES",
        InteractionOutcome.SKIP,
        at=old,
        lane="ADULT",
        dwell_ms=900,
        info_opened=True,
        **log,
    )
    await shop(
        sm,
        uid,
        "DRESSES_DRESSES",
        ShopInteractionOutcome.SKIP,
        at=old,
        dwell_ms=900,
        info_opened=True,
        **log,
    )
    await feed_signals.null_stale_positions(sm, days=14, batch=100)
    await retention.null_stale_shop_positions(sm, days=14, batch=100)
    async with sm() as s:
        ii = await s.scalar(select(ItemInteraction))
        si = await s.scalar(select(ShopInteraction))
    assert ii is not None and si is not None
    assert all(getattr(ii, c) is None for c in ITEM_POS)
    assert all(getattr(si, c) is None for c in SHOP_POS)
    # Само решение и внимание живут со строкой (90 дней).
    assert (ii.dwell_ms, ii.info_opened, si.dwell_ms, si.info_opened) == (900, True, 900, True)
    assert set(ITEM_POS) >= {"page_seq", "explore_propensity", "variant", "policy_version"}


async def test_serve_meta_ttl_runs_from_first_page_and_fields_are_capped(
    r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт 25.09: срок хэша меты считается от первой страницы и не продлевается следующими (иначе
    поле страницы 1 жило бы дольше опубликованных 2 ч); полей карточек не больше потолка
    отданного Shop, а счёт страниц и позиций за потолком продолжается."""
    assert Settings.model_fields["feed_log_meta_ttl_sec"].metadata[-1].le == 7200
    monkeypatch.setattr(engine_on, "shop_feed_served_max", 50)
    uid, stream = 4242, "shop:main"
    key = feed_log.meta_key(uid, stream)

    async def page(ids: list[int], reset: bool = False) -> int | None:
        return await feed_log.record_page(
            r, engine_on, user_id=uid, stream=stream, ids=ids, reset=reset, variant="v2", policy="p"
        )

    assert await page(list(range(1, 11)), reset=True) == 1
    ttl0 = await r.ttl(key)
    assert 0 < ttl0 <= engine_on.feed_log_meta_ttl_sec
    await r.expire(key, 100)  # «прошло время» — следующая страница срок не продлевает
    for n in range(1, 7):
        await page(list(range(n * 10 + 1, n * 10 + 11)))
    assert 0 < await r.ttl(key) <= 100
    cards = [f for f in await r.hkeys(key) if not str(f).startswith("_")]  # type: ignore[misc]
    assert len(cards) == 50, len(cards)  # 70 отдано, полей — потолок
    last = await feed_log.lookup(r, user_id=uid, stream=stream, item_id=50)
    assert last is not None and last.page_seq == 5 and last.deck_position == 49
    assert await feed_log.lookup(r, user_id=uid, stream=stream, item_id=51) is None
    assert await page([999]) == 8  # счёт страниц за потолком идёт дальше
    # Новая сессия (первая страница) — ключ заново и срок заново.
    await page([1], reset=True)
    assert await r.ttl(key) > 100


async def test_serve_meta_recreated_between_transactions_still_expires(
    r: Redis, engine_on: Settings
) -> None:
    """Повторный гейт 25.09 (M-1): ключ меты исчез между счётчиком страниц и записью полей
    (истёк срок посреди листания, `forget` при удалении аккаунта) — HSET пересоздаёт его, и у
    пересозданного обязан быть срок, иначе связка «человек → отданные id» живёт вечно."""
    uid, stream = 4343, "darom"
    key = feed_log.meta_key(uid, stream)

    class _Racy:
        """Прокси Valkey: во второй транзакции ключа уже нет (как после истечения или forget)."""

        def __init__(self, inner: Redis) -> None:
            self.inner, self.n = inner, 0

        def pipeline(self, transaction: bool = True):  # type: ignore[no-untyped-def]
            self.n += 1
            pipe = self.inner.pipeline(transaction=transaction)
            if self.n == 2:
                pipe.delete(key)
            return pipe

        async def hset(self, name: str, *args, **kwargs):  # type: ignore[no-untyped-def]
            await self.inner.delete(key)  # запись полей вне транзакции — ключ уже исчез
            return await self.inner.hset(name, *args, **kwargs)

        def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
            return getattr(self.inner, name)

    seq = await feed_log.record_page(
        _Racy(r),  # type: ignore[arg-type]
        engine_on,
        user_id=uid,
        stream=stream,
        ids=[1, 2, 3],
        reset=True,
        variant="v2",
        policy="p",
    )
    assert seq == 1
    assert await r.exists(key)
    assert 0 < await r.ttl(key) <= engine_on.feed_log_meta_ttl_sec


async def test_account_deletion_forgets_serve_meta_and_taste(
    api: httpx.AsyncClient, sm: SM, r: Redis, engine_on: Settings
) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990001013")
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=now() - timedelta(hours=2)
    )
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now())
    await feed_log.record_page(
        r, engine_on, user_id=uid, stream="darom", ids=[1, 2], reset=True, variant="v2", policy="p"
    )
    resp = await api.delete("/users/me", headers=_auth(uid))
    assert resp.status_code == 204, resp.text
    assert await r.exists(feed_log.meta_key(uid, "darom")) == 0
    async with sm() as s:
        assert (
            await s.scalar(
                select(func.count())
                .select_from(UserFeatureTaste)
                .where(UserFeatureTaste.user_id == uid)
            )
            == 0
        )
