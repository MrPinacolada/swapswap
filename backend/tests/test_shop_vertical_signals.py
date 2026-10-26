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
from app.services import feed_log, feed_profile
from app.services.feed_profile import Ev, RewardCtx
from app.workers import feed_signals
from tests.test_shop_api import _auth, _feed_ids, _seed_shop, _user

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "feed_signals_enabled", True)


@pytest.fixture
def views_on(on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """`POST /shop/views` шлёт только лента 2.0 — до релиза ручка за флагом 2.0 (security 20.10)."""


async def _served(uid: int, pid: int, *, explore: bool, stream: str = "main") -> None:
    """Карточка в логе выдачи сервера, как после страницы ленты."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await r.hset(
            feed_log.meta_key(uid, feed_log.shop_stream(stream)),
            str(pid),
            feed_log._pack(1, 0, explore, 0.1 if explore else None, "treatment", "shop-v2-1", None),
        )
    finally:
        await r.aclose()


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


async def test_scroll_past_a_saved_product_is_not_a_skip(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    """Гейт 26.10, tester M-6: сохранила на экране товара, вернулась и пролистнула — не отказ.
    Крестик по-прежнему отказ (тест выше)."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571008")
    r = await api.post(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid), json={})
    assert r.status_code == 200

    await _skip(api, uid, ids["a2"], gesture="scroll", ui="vertical")

    async with sm() as s:
        assert (
            await s.scalar(
                select(ShopSwipeLeft).where(
                    ShopSwipeLeft.user_id == uid, ShopSwipeLeft.product_id == ids["a2"]
                )
            )
        ) is None
    assert [r.outcome for r in await _rows(sm, uid)] == [ShopInteractionOutcome.HEART]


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
    api: httpx.AsyncClient, sm: SM, views_on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571008")
    await _served(uid, ids["a1"], explore=True)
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
                # Метка ε от клиента без лога выдачи — не верим (security 20.10 M-1).
                {
                    "product_id": ids["a3"],
                    "ui": "carousel",
                    "source": "?",
                    "returns": "2",
                    "explore": True,
                },
                # Повтор той же пары внутри пакета — одна строка (L-1).
                {"product_id": ids["a1"], "session_seq": 4, "visible_ms": 900},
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
    assert (rows[1].ui, rows[1].source, rows[1].returns, rows[1].explore) == (None, None, 2, None)


async def test_views_batch_is_capped(api: httpx.AsyncClient, sm: SM, views_on: None) -> None:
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


async def _decide(
    sm: SM,
    uid: int,
    pid: int,
    *,
    heart: bool,
    seq: int = 5,
    explore: bool = True,
    served: bool = True,
) -> None:
    """Строка решения ленты 2.0. `served` — карточка была в логе выдачи (`page_seq` есть)."""
    async with sm() as s, s.begin():
        s.add(
            ShopInteraction(
                user_id=uid,
                product_id=pid,
                outcome=ShopInteractionOutcome.HEART if heart else ShopInteractionOutcome.SKIP,
                lane="ADULT",
                session_seq=seq,
                explore=explore,
                page_seq=1 if served else None,
                ui="vertical",
                source="feed",
            )
        )


async def _view(sm: SM, uid: int, pid: int, *, seq: int = 5) -> None:
    async with sm() as s, s.begin():
        s.add(
            ShopView(
                user_id=uid,
                product_id=pid,
                session_seq=seq,
                explore=True,
                ui="vertical",
                source="feed",
            )
        )


async def _compute_coec(sm: SM, preset: dict[str, str]) -> dict[str, str]:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        key = feed_signals.COEC_BASELINE_KEY
        await r.delete(key)
        if preset:
            await r.hset(key, mapping=preset)
        async with sm() as s:
            await feed_signals.compute_coec_baseline(s, r)
        return await r.hgetall(key)
    finally:
        await r.aclose()


async def test_coec_counts_only_epsilon_shop_impressions_above_the_threshold(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(feed_signals, "COEC_MIN_N", 10)
    ids = await _seed_shop(sm)
    users = [await _user(sm, f"+7999557120{i:02d}") for i in range(16)]
    # 8 решений ε по картам из лога выдачи (2 сердца) и 4 просмотра — 12 показов разных людей.
    for i, uid in enumerate(users[:8]):
        await _decide(sm, uid, ids["a1"], heart=i < 2)
    for uid in users[8:12]:
        await _view(sm, uid, ids["a1"])
    # Мимо: повтор той же пары (человек, товар), ранжированные показы, ε только по метке клиента.
    for _ in range(5):
        await _decide(sm, users[2], ids["a1"], heart=False)
        await _view(sm, users[3], ids["a1"])
    for _ in range(30):
        await _decide(sm, users[12], ids["a3"], heart=True, explore=False)
    for uid in users[13:16]:
        await _decide(sm, uid, ids["a3"], heart=True, served=False)

    got = await _compute_coec(sm, {"rate:11_30": "0.200000", "n:11_30": "500"})
    assert got["n:1_10"] == "12" and float(got["rate:1_10"]) == pytest.approx(2 / 12, abs=1e-6)
    # Бакет без данных не стёрт: прежнее значение держится до набора.
    assert got["rate:11_30"] == "0.200000"
    assert "n:31_60" not in got


async def test_coec_caps_one_person_per_bucket(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Security 20.10 (M-1): один аккаунт кривую всех не переписывает — его вклад в бакет
    ограничен."""
    monkeypatch.setattr(feed_signals, "COEC_MIN_N", 1)
    monkeypatch.setattr(feed_signals, "COEC_USER_BUCKET_CAP", 2)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571300")
    other = await _user(sm, "+79995571301")
    for key in ("a1", "a2", "a3", "a4"):
        await _view(sm, uid, ids[key])
    await _decide(sm, other, ids["a1"], heart=True)

    got = await _compute_coec(sm, {})
    assert got["n:1_10"] == "3" and float(got["rate:1_10"]) == pytest.approx(1 / 3, abs=1e-6)


async def test_coec_deep_buckets_replace_the_deck_tail(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Бакеты 31–60 и 61+ ленты 2.0 заменяют хвост колоды `31_plus`: двойного счёта нет."""
    monkeypatch.setattr(feed_signals, "COEC_MIN_N", 1)
    ids = await _seed_shop(sm)
    a = await _user(sm, "+79995571310")
    b = await _user(sm, "+79995571311")
    await _view(sm, a, ids["a1"], seq=45)
    await _decide(sm, b, ids["a1"], heart=True, seq=70)

    got = await _compute_coec(sm, {"rate:31_plus": "0.100000", "n:31_plus": "300"})
    assert (got["n:31_60"], got["rate:31_60"]) == ("1", "0.000000")
    assert (got["n:61_plus"], got["rate:61_plus"]) == ("1", "1.000000")
    assert "rate:31_plus" not in got and "n:31_plus" not in got


# ── Пробелы DoD по подписи tester 20.10 ──────────────────────────────────────────────────────


async def test_duel_is_gone(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    """«Дуэль» снята (волна 2): ручки нет."""
    await _seed_shop(sm)
    uid = await _user(sm, "+79995571320")
    r = await api.get("/shop/duel?fresh=1", headers=_auth(uid))
    assert r.status_code == 404


async def test_skip_has_its_own_window(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    """Пролистывание шлёт скип на каждую вещь дольше 0,5 с: у скипа своё окно (180 в минуту),
    общий потолок действий (60) его не режет."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571321")
    pids = sorted(ids.values())
    codes = set()
    for i in range(61):
        r = await api.post(f"/shop/products/{pids[i % len(pids)]}/skip", headers=_auth(uid))
        codes.add(r.status_code)
    assert codes == {204}


def test_epoch_norms_are_split_by_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    """Нормы по (линия, `ui`): с 2.0 в эпохе только вертикальная лента; Даром — всегда."""
    base = {
        "uid": 1,
        "src": feed_profile.SRC_SHOP,
        "kind": "SKIP",
        "pair": 1,
        "ts": datetime.now(UTC),
        "cat": "DRESSES",
        "grp": "DRESSES",
        "lane": "ADULT",
    }
    deck = Ev(**base)  # type: ignore[arg-type]
    vertical = Ev(**{**base, "ui": "vertical"})  # type: ignore[arg-type]
    # С релизом 2.0 лента магазинов только вертикальная: колодные строки в нормы не идут.
    assert feed_profile.in_epoch(vertical) and not feed_profile.in_epoch(deck)


def test_coec_reads_deep_buckets_without_the_deck_tail() -> None:
    legacy = feed_profile.parse_pop(
        {}, {"rate:1_10": "0.2", "n:1_10": "100", "rate:31_plus": "0.1", "n:31_plus": "100"}
    )
    assert "31_plus" in legacy.coec
    assert legacy.coec_factor(70) == pytest.approx(0.1 / 0.15)  # хвост колоды для 61+
    new = feed_profile.parse_pop(
        {},
        {
            "rate:1_10": "0.2",
            "n:1_10": "100",
            "rate:31_60": "0.1",
            "n:31_60": "100",
            "rate:31_plus": "0.05",
            "n:31_plus": "100",
        },
    )
    assert "31_plus" not in new.coec  # без двойного счёта
    assert new.coec_factor(45) == pytest.approx(0.1 / 0.15)


# ── Сердце системы (m21) ──────────────────────────────────────────────────────────────────────


async def test_system_heart_is_visible_but_does_not_teach(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    """Гейт 26.10 (tester, решение владельца «помечать как системное»): сердце роста Шкафа видно
    в сохранённом, но не считается в порог пушей вкуса и в коридор цен; её собственное сердце
    поверх снимает признак и пишется её решением."""
    from app.services import shop_profile, shop_service, taste_push

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995571009")
    async with sm() as s, s.begin():
        for key in ("a1", "a2", "a3"):
            await shop_service.favorite_add(s, user_id=uid, product_id=ids[key], by_system=True)
        await s.execute(  # система поставила их давно
            update(ShopFavorite)
            .where(ShopFavorite.user_id == uid)
            .values(created_at=datetime.now(UTC) - timedelta(days=20))
        )
    async with sm() as s:
        rows = list(await s.scalars(select(ShopFavorite).where(ShopFavorite.user_id == uid)))
        assert len(rows) == 3 and all(r.by_system for r in rows)
        assert not await taste_push.measured(s, uid)
        prof = await shop_profile.load(s, None, get_settings(), user_id=uid, position="main")
        assert (prof.price_lo, prof.price_hi) == (None, None)
    assert await _rows(sm, uid) == []  # не её решения
    # Те же три сердца, будь они её, коридор дали бы — проверка выше не пустая.
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopFavorite).where(ShopFavorite.user_id == uid).values(by_system=False)
        )
    async with sm() as s:
        prof = await shop_profile.load(s, None, get_settings(), user_id=uid, position="main")
        assert prof.price_lo is not None and await taste_push.measured(s, uid) is False
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopFavorite).where(ShopFavorite.user_id == uid).values(by_system=True)
        )

    r = await api.post(f"/shop/products/{ids['a2']}/favorite", headers=_auth(uid), json={})
    assert r.status_code == 200
    async with sm() as s:
        mine = await s.scalar(
            select(ShopFavorite).where(
                ShopFavorite.user_id == uid, ShopFavorite.product_id == ids["a2"]
            )
        )
        assert mine is not None and mine.by_system is False
        assert datetime.now(UTC) - mine.created_at < timedelta(minutes=1)  # дата — её сердца
    assert [j.outcome for j in await _rows(sm, uid)] == [ShopInteractionOutcome.HEART]
