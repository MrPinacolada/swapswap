"""Сигналы вертикальной ленты магазинов, волна 2 SWAP 2.0 (`11-wave2-spec.md` 5.1, `04` §3).

Приёмка:
- жест скрытия только повышается: крестик после пролистывания — новое решение со строкой журнала
  и сроком `max(старый, новый)`; пролистывание после крестика не укорачивает 7 дней до 3 и не
  трогает `created_at`; повтор того же жеста — ретрай;
- крестик на сохранённой снимает сердце в той же транзакции (UNHEART + SKIP);
- `reclaim` пишет UNSKIP, и решение пары гасит скип;
- поля решения (`ui`, `gesture`, `source`, скорость, «почему») — у всех решений, у сердца тоже;
- R1: крестик весит `shop_dismiss_w` при любом флаге внимания; пролистывание — по скорости
  жеста, самое быстрое легче крестика, и настройки с обратным порядком не загружаются;
- `POST /shop/views` — пакет до 50 строк, неизвестные товары молча отбрасываются;
- под фильтром пролистнутое не прячется, а идёт после ещё не виденного; крестик прячет всегда;
- кривая усталости: только ε-показы ленты магазинов, порог держит прежнее значение.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.enums import ShopInteractionOutcome, TasteLane
from app.models.new_accent import ShopView
from app.models.shop import ShopFavorite, ShopSwipeLeft
from app.models.shop_interaction import ShopInteraction
from app.services import feed_profile
from app.services.feed_profile import Ev, RewardCtx
from app.workers import feed_signals
from tests.test_shop_api import _auth, _feed_ids, _seed_shop, _user

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "feed_signals_enabled", True)


async def _rows(sm: SM, uid: int) -> list[ShopInteraction]:
    async with sm() as s:
        q = select(ShopInteraction).where(ShopInteraction.user_id == uid)
        return list(await s.scalars(q.order_by(ShopInteraction.id)))


async def _hidden(sm: SM, uid: int, pid: int) -> ShopSwipeLeft:
    async with sm() as s:
        row = await s.scalar(
            select(ShopSwipeLeft).where(
                ShopSwipeLeft.user_id == uid, ShopSwipeLeft.product_id == pid
            )
        )
        assert row is not None
        return row


def _days_left(row: ShopSwipeLeft) -> float:
    return (row.until - datetime.now(UTC)).total_seconds() / 86_400


async def _skip(api: httpx.AsyncClient, uid: int, pid: int, **body: object) -> None:
    r = await api.post(f"/shop/products/{pid}/skip", headers=_auth(uid), json=body)
    assert r.status_code == 204, r.text


# ── Жест скрытия ─────────────────────────────────────────────────────────────────────────────


async def test_scroll_hides_for_three_days_and_logs_the_vertical_fields(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571001")
    await _skip(
        api,
        uid,
        ids["a1"],
        gesture="scroll",
        ui="vertical",
        source="feed",
        exit="flick",
        exit_v=1800,
        view_ms_total=2600,
        returns=1,
        reason_kind="look_gap",
        dwell_ms=900,
    )

    row = await _hidden(sm, uid, ids["a1"])
    assert row.gesture == "scroll" and 2.9 < _days_left(row) <= 3.0
    (j,) = await _rows(sm, uid)
    assert (j.outcome, j.gesture, j.ui, j.source, j.exit, j.exit_v) == (
        ShopInteractionOutcome.SKIP,
        "scroll",
        "vertical",
        "feed",
        "flick",
        1800,
    )
    assert (j.view_ms_total, j.returns, j.reason_kind, j.photos_total) == (2600, 1, "look_gap", 1)


async def test_dismiss_after_scroll_is_a_new_decision_and_extends_to_seven_days(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571002")
    await _skip(api, uid, ids["a1"], gesture="scroll", ui="vertical")
    before = await _hidden(sm, uid, ids["a1"])
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopSwipeLeft)
            .where(ShopSwipeLeft.id == before.id)
            .values(created_at=datetime.now(UTC) - timedelta(hours=1))
        )

    await _skip(api, uid, ids["a1"], gesture="dismiss", ui="vertical")

    after = await _hidden(sm, uid, ids["a1"])
    assert after.gesture == "dismiss" and 6.9 < _days_left(after) <= 7.0
    assert datetime.now(UTC) - after.created_at < timedelta(minutes=1)
    assert [(r.outcome, r.gesture) for r in await _rows(sm, uid)] == [
        (ShopInteractionOutcome.SKIP, "scroll"),
        (ShopInteractionOutcome.SKIP, "dismiss"),
    ]


async def test_scroll_after_dismiss_changes_nothing(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571003")
    await _skip(api, uid, ids["a1"], gesture="dismiss")
    before = await _hidden(sm, uid, ids["a1"])

    await _skip(api, uid, ids["a1"], gesture="scroll")
    await _skip(api, uid, ids["a1"], gesture="dismiss")  # дабл-тап — ретрай

    after = await _hidden(sm, uid, ids["a1"])
    assert (after.gesture, after.until, after.created_at) == (
        "dismiss",
        before.until,
        before.created_at,
    )
    assert len(await _rows(sm, uid)) == 1


async def test_old_client_skip_without_gesture_hides_for_seven_days(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571004")
    r = await api.post(f"/shop/products/{ids['a1']}/skip", headers=_auth(uid))
    assert r.status_code == 204
    row = await _hidden(sm, uid, ids["a1"])
    assert row.gesture is None and 6.9 < _days_left(row) <= 7.0
    (j,) = await _rows(sm, uid)
    assert (j.gesture, j.ui) == (None, None)


async def test_heart_gesture_on_a_skip_is_dropped(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571005")
    await _skip(api, uid, ids["a1"], gesture="double_tap", exit_v=3000)
    row = await _hidden(sm, uid, ids["a1"])
    assert row.gesture is None and _days_left(row) > 6.9
    (j,) = await _rows(sm, uid)
    assert (j.gesture, j.exit_v) == (None, None)


async def test_dismiss_on_a_saved_product_drops_the_heart_in_one_request(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571006")
    h = _auth(uid)
    r = await api.post(
        f"/shop/products/{ids['a2']}/favorite",
        headers=h,
        json={"ui": "vertical", "gesture": "double_tap", "source": "feed"},
    )
    assert r.status_code == 200

    await _skip(api, uid, ids["a2"], gesture="dismiss", ui="vertical")

    async with sm() as s:
        assert (
            await s.scalars(select(ShopFavorite).where(ShopFavorite.user_id == uid))
        ).all() == []
    rows = await _rows(sm, uid)
    assert [(r.outcome, r.gesture) for r in rows] == [
        (ShopInteractionOutcome.HEART, "double_tap"),
        (ShopInteractionOutcome.UNHEART, None),
        (ShopInteractionOutcome.SKIP, "dismiss"),
    ]
    assert rows[0].ui == "vertical" and rows[0].source == "feed"


async def test_reclaim_logs_unskip(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571007")
    await _skip(api, uid, ids["a1"], gesture="dismiss")
    r = await api.post(f"/shop/products/{ids['a1']}/reclaim", headers=_auth(uid))
    assert r.status_code == 204
    assert [r.outcome for r in await _rows(sm, uid)] == [
        ShopInteractionOutcome.SKIP,
        ShopInteractionOutcome.UNSKIP,
    ]


# ── Решение пары ─────────────────────────────────────────────────────────────────────────────


def _ev(kind: str, **kw: object) -> Ev:
    base: dict[str, object] = {
        "uid": 1,
        "src": feed_profile.SRC_SHOP,
        "kind": kind,
        "pair": 10,
        "ts": datetime.now(UTC),
        "cat": "DRESSES",
        "grp": "DRESSES",
        "lane": TasteLane.ADULT.value,
    }
    base.update(kw)
    return Ev(**base)  # type: ignore[arg-type]


def _ctx(s: Settings, *, attention: bool) -> RewardCtx:
    return RewardCtx(
        s=s,
        refs={TasteLane.ADULT: feed_profile.DwellRef(ln_med=7.8, sigma=0.6)},
        attention_on={feed_profile.SRC_SHOP: attention},
    )


@pytest.mark.parametrize("attention", [True, False])
def test_dismiss_is_always_the_hard_minus(attention: bool) -> None:
    s = get_settings()
    ev = _ev("SKIP", gesture="dismiss", dwell=9000, photos=3, zoomed=True)
    assert feed_profile._skip_reward(ev, TasteLane.ADULT, _ctx(s, attention=attention)) == (
        s.shop_dismiss_w,
        0.0,
    )


def test_scroll_weight_grows_with_speed_and_stays_below_the_cross() -> None:
    s = get_settings()
    slow = feed_profile.scroll_weight(s.shop_scroll_v_slow, s)
    mid = feed_profile.scroll_weight((s.shop_scroll_v_slow + s.shop_scroll_v_fast) // 2, s)
    fast = feed_profile.scroll_weight(20_000, s)
    assert slow == 1.0 == feed_profile.scroll_weight(None, s)
    assert slow < mid < fast == pytest.approx(s.shop_scroll_w_max)
    assert fast < s.shop_dismiss_w


def test_fast_scroll_does_not_get_the_time_based_fast_weight() -> None:
    """Быстрый вес по времени на экране (×1,5 при dwell < 1,2 с) — у свайпа колоды, не у
    пролистывания: у него вес по скорости (решение владельца 20.10)."""
    s = get_settings()
    ctx = _ctx(s, attention=True)
    quick = {"dwell": 600, "photos": 1, "zoomed": False, "info": False}
    deck = feed_profile._skip_reward(_ev("SKIP", **quick), TasteLane.ADULT, ctx)
    scroll = feed_profile._skip_reward(
        _ev("SKIP", gesture="scroll", exit_v=s.shop_scroll_v_slow, **quick), TasteLane.ADULT, ctx
    )
    assert deck[0] == s.attention_fast_mult
    assert scroll[0] == 1.0


def test_scroll_weight_settings_must_stay_below_the_cross() -> None:
    with pytest.raises(ValidationError):
        Settings(shop_scroll_w_max=1.5, shop_dismiss_w=1.5)
    with pytest.raises(ValidationError):
        Settings(shop_scroll_v_slow=2000, shop_scroll_v_fast=1000)


def test_unskip_cancels_the_skip_of_the_pair() -> None:
    s = get_settings()
    ctx = _ctx(s, attention=False)
    t = datetime.now(UTC)
    skip = _ev("SKIP", gesture="dismiss", ts=t)
    assert feed_profile.pair_decision([skip], ctx) is not None
    unskip = _ev("UNSKIP", ts=t + timedelta(seconds=5))
    assert feed_profile.pair_decision([skip, unskip], ctx) is None


# ── Просмотры ────────────────────────────────────────────────────────────────────────────────


async def test_views_batch_keeps_known_products_and_clamps_garbage(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571008")
    r = await api.post(
        "/shop/views",
        headers=_auth(uid),
        json={
            "views": [
                {
                    "product_id": ids["a1"],
                    "session_seq": 4,
                    "visible_ms": 300,
                    "gesture": "scroll",
                    "ui": "vertical",
                    "explore": True,
                    "page": 1,
                    "source": "feed",
                    "exit_v": 99_999,
                },
                {"product_id": ids["a3"], "ui": "carousel", "source": "?", "returns": "2"},
                {"product_id": 999_999_999},
            ]
        },
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        rows = list(await s.scalars(select(ShopView).order_by(ShopView.id)))
    assert [(v.product_id, v.user_id) for v in rows] == [(ids["a1"], uid), (ids["a3"], uid)]
    assert (rows[0].explore, rows[0].page, rows[0].exit_v, rows[0].gesture) == (
        True,
        1,
        20_000,
        "scroll",
    )
    assert (rows[1].ui, rows[1].source, rows[1].returns) == (None, None, 2)


async def test_views_batch_is_capped(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571009")
    body = {"views": [{"product_id": ids["a1"]}] * 51}
    r = await api.post("/shop/views", headers=_auth(uid), json=body)
    assert r.status_code == 422


async def test_views_are_not_written_while_signals_are_off(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571010")
    r = await api.post(
        "/shop/views", headers=_auth(uid), json={"views": [{"product_id": ids["a1"]}]}
    )
    assert r.status_code == 204
    async with sm() as s:
        assert (await s.scalars(select(ShopView))).all() == []


# ── Выдача под фильтром ──────────────────────────────────────────────────────────────────────


async def test_under_a_filter_scrolled_comes_back_last_and_dismissed_never(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571011")
    await _skip(api, uid, ids["a1"], gesture="scroll")
    await _skip(api, uid, ids["a3"], gesture="dismiss")

    plain, _ = await _feed_ids(api, uid)
    assert ids["a1"] not in plain and ids["a3"] not in plain

    filtered, _ = await _feed_ids(api, uid, categories="DRESSES")
    assert ids["a3"] not in filtered
    assert filtered[-1] == ids["a1"]
    assert ids["a4"] in filtered and filtered.index(ids["a4"]) < filtered.index(ids["a1"])


# ── Кривая усталости ─────────────────────────────────────────────────────────────────────────


async def _seed_coec(sm: SM, uid: int, pid: int, n: int, *, explore: bool, hearts: int) -> None:
    async with sm() as s, s.begin():
        for i in range(n):
            s.add(
                ShopInteraction(
                    user_id=uid,
                    product_id=pid,
                    outcome=ShopInteractionOutcome.HEART
                    if i < hearts
                    else ShopInteractionOutcome.SKIP,
                    lane="ADULT",
                    session_seq=5,
                    explore=explore,
                    ui="vertical",
                    source="feed",
                )
            )


async def test_coec_counts_only_epsilon_shop_impressions_above_the_threshold(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(feed_signals, "COEC_MIN_N", 10)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571012")
    await _seed_coec(sm, uid, ids["a1"], 8, explore=True, hearts=2)
    async with sm() as s, s.begin():
        for _ in range(4):
            s.add(
                ShopView(
                    user_id=uid,
                    product_id=ids["a1"],
                    session_seq=5,
                    explore=True,
                    ui="vertical",
                    source="feed",
                )
            )
    await _seed_coec(sm, uid, ids["a3"], 30, explore=False, hearts=30)  # ранжированные — мимо

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        key = feed_signals.COEC_BASELINE_KEY
        await r.delete(key)
        await r.hset(key, mapping={"rate:11_30": "0.200000", "n:11_30": "500"})
        async with sm() as s:
            await feed_signals.compute_coec_baseline(s, r)
        got = await r.hgetall(key)
    finally:
        await r.aclose()
    # 8 решений + 4 просмотра ε в бакете 1–10: 2 сердца из 12.
    assert got["n:1_10"] == "12" and float(got["rate:1_10"]) == pytest.approx(2 / 12, abs=1e-6)
    # Бакет без данных не стёрт: прежнее значение держится до набора.
    assert got["rate:11_30"] == "0.200000"
    assert "n:31_60" not in got
