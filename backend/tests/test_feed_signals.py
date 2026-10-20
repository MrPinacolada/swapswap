"""Поведенческие сигналы ленты (docs/architecture/feed-signals.md, v1 + §12).

Покрытие по FR: транзакционность записи со свайпом (§4.3) · клэмпы (§4.1) · UNFAVORITE (§9 п.1)
· лесенка глубоких исходов включая сторно (§12.3) · rate-limit (§4.4) · ретеншн батчами
(§3.3/§12.1) · сырьё и агрегат — всем (D-127, договорное основание) · мастер-флаг OFF =
поля молча игнорируются (§6) · одна голова alembic.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    TasteLane,
    TasteSeason,
    WardrobeSourceType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.wardrobe_item import WardrobeItem
from app.schemas.swipe import SwipeRightIn
from app.services import feed_signal_service
from app.workers.feed_signals import (
    COEC_BASELINE_KEY,
    compute_coec_baseline,
    flush_signals,
    null_stale_positions,
    purge_item_interactions,
    recompute_taste,
    recompute_taste_profiles,
)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def signals_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мастер-флаг §6 в тестах включается явно (дефолт False — это тоже проверяемый контракт).
    Setattr-on-singleton — паттерн conftest (никогда cache_clear)."""
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)


async def _user(sm: async_sessionmaker, phone: str, *, opt_in: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", taste_profile_opt_in=opt_in)
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker, *, key: str = "DRESSES_DRESSES", group: str = "DRESSES"
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Платья", base_price_points=9, group_key=group)
        s.add(c)
        await s.flush()
        return c.id


async def _item(sm: async_sessionmaker, owner_id: int, category_id: int, *, photos: int = 1) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=[f"items/{i}.jpg" for i in range(photos)],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _interactions(sm: async_sessionmaker) -> list[ItemInteraction]:
    async with sm() as s:
        return list((await s.scalars(select(ItemInteraction).order_by(ItemInteraction.id))).all())


# --- транзакционность: строка едет тем же коммитом, что свайп (§4.3) ---------------------


async def test_swipe_right_writes_interaction_in_same_commit(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    giver = await _user(sm, "+79910000001")
    taker = await _user(sm, "+79910000002", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid, photos=3)

    r = await api.post(
        "/swipes/right",
        json={
            "item_id": item,
            "interaction_id": "req-0000000000000001",
            "dwell_ms": 2500,
            "photo_views": 2,
            "zoomed": True,
            "position": 3,
            "session_seq": 7,
        },
        headers=_auth(taker),
    )
    assert r.status_code == 204, r.text
    rows = await _interactions(sm)
    assert len(rows) == 1
    row = rows[0]
    assert row.user_id == taker and row.item_id == item
    assert row.outcome == InteractionOutcome.FAVORITE
    assert row.category_key == "DRESSES_DRESSES" and row.group_key == "DRESSES"
    assert (row.dwell_ms, row.photo_views, row.zoomed) == (2500, 2, True)
    assert (row.position, row.session_seq) == (3, 7)
    # deck-колонки заполняет колода (волна 2) — запись свайпа их не трогает
    assert row.explore is None and row.deck_position is None
    async with sm() as s:  # обе строки — из одного коммита
        assert await s.scalar(select(func.count()).select_from(Favorite)) == 1


async def test_failed_swipe_writes_no_interaction(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """Свайп не прошёл (404) → сигналу не с чем ехать: нет отдельной коммит-точки (§4.3)."""
    taker = await _user(sm, "+79910000011", opt_in=True)
    r = await api.post(
        "/swipes/left", json={"item_id": 999_999, "dwell_ms": 500}, headers=_auth(taker)
    )
    assert r.status_code == 404
    assert await _interactions(sm) == []


async def test_idempotent_reswipe_writes_no_second_row(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """«Показ = решение»: идемпотентный повтор свайпа — не новое решение (§12.1)."""
    giver = await _user(sm, "+79910000021")
    taker = await _user(sm, "+79910000022", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    for iid in ("first-00000000001", "second-0000000001"):
        r = await api.post(
            "/swipes/right",
            json={"item_id": item, "interaction_id": iid},
            headers=_auth(taker),
        )
        assert r.status_code == 204
    assert len(await _interactions(sm)) == 1


async def test_interaction_id_dedups_a_real_second_decision(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """Дедуп §3.1 ловит именно РЕТРАЙ вызова: после reclaim (D-31) повторный left — реальный
    insert, и только одинаковый interaction_id удерживает от второй строки."""
    giver = await _user(sm, "+79910000031")
    taker = await _user(sm, "+79910000032", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    body = {"item_id": item, "interaction_id": "retry-000000000001"}
    assert (await api.post("/swipes/left", json=body, headers=_auth(taker))).status_code == 204
    assert (
        await api.post(f"/swipes/missed/{item}/reclaim", headers=_auth(taker))
    ).status_code == 204
    # тот же interaction_id → ретрай уже записанного вызова, строка не плодится
    assert (await api.post("/swipes/left", json=body, headers=_auth(taker))).status_code == 204
    assert len(await _interactions(sm)) == 1
    # новый interaction_id (после второго reclaim) → настоящее второе решение
    assert (
        await api.post(f"/swipes/missed/{item}/reclaim", headers=_auth(taker))
    ).status_code == 204
    body2 = {"item_id": item, "interaction_id": "fresh-000000000001"}
    assert (await api.post("/swipes/left", json=body2, headers=_auth(taker))).status_code == 204
    assert len(await _interactions(sm)) == 2


# --- клэмпы (§4.1: мусор не роняет свайп) ------------------------------------------------


async def test_garbage_signal_values_are_clamped_not_422(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    giver = await _user(sm, "+79910000041")
    taker = await _user(sm, "+79910000042", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid, photos=1)
    r = await api.post(
        "/swipes/right",
        json={
            "item_id": item,
            "dwell_ms": 999_999_999,  # → потолок 120_000
            "photo_views": 15,  # схема зажмёт до 20, сервер — до len(photos)=1 (§4.5)
            "position": -5,  # → 0
            "session_seq": "мусор",  # → None
            "zoomed": "не-буль",  # → None
            "interaction_id": "x",  # короче 8 → None (дедупа нет, свайп жив)
        },
        headers=_auth(taker),
    )
    assert r.status_code == 204, r.text
    row = (await _interactions(sm))[0]
    assert row.dwell_ms == 120_000
    assert row.photo_views == 1
    assert row.position == 0
    assert row.session_seq is None
    assert row.zoomed is None


async def test_item_id_is_not_telemetry_still_422(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    taker = await _user(sm, "+79910000051", opt_in=True)
    r = await api.post("/swipes/right", json={"item_id": "мусор"}, headers=_auth(taker))
    assert r.status_code == 422  # бизнес-поле, не сигнальный довесок


@pytest.mark.parametrize("field", ["dwell_ms", "photo_views", "position", "session_seq"])
@pytest.mark.parametrize(
    "bad", [float("inf"), float("-inf"), float("nan"), float("1e999")], ids=repr
)
def test_nonfinite_float_signals_clamp_to_none(field: str, bad: float) -> None:
    """Ревью 2026-08-28: json.loads (внутри Request.json) принимает нестандартные токены
    Infinity/NaN/1e999 — inf ронял свайп 500-кой (OverflowError в int(v) мимо pydantic),
    nan давал 422; доктрина §4.1 «клэмп, не 422» требует None для каждого поля."""
    m = SwipeRightIn(item_id=1, **{field: bad})  # type: ignore[arg-type]
    assert getattr(m, field) is None


async def test_swipe_with_infinity_dwell_is_204_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """E2E тот же клэмп: нестандартные токены `Infinity`/`NaN` прямо на проводе — json.loads
    внутри Request.json их принимает и отдаёт float('inf')/float('nan') в валидатор; свайп
    обязан пройти, поля лечь NULL."""
    giver = await _user(sm, "+79910000061")
    taker = await _user(sm, "+79910000062", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    r = await api.post(
        "/swipes/right",
        content=f'{{"item_id": {item}, "dwell_ms": Infinity, "photo_views": NaN}}'.encode(),
        headers={**_auth(taker), "Content-Type": "application/json"},
    )
    assert r.status_code == 204, r.text
    row = (await _interactions(sm))[0]
    assert row.dwell_ms is None and row.photo_views is None


# --- визибилити-гейт левого свайпа (ревью 2026-08-28) ------------------------------------


async def test_left_swipe_on_invisible_item_writes_no_signals(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """Симметрия с гейтом right (add_favorite отдаёт 404/422 по невидимой вещи): left принимает
    любой существующий item_id, но не-ACTIVE вещь юзеру никогда не показывалась — ни строки
    interactions, ни dwell/zoom-инкрементов трубы A по ней быть не должно. Сам скип пишется
    как раньше (swipe_lefts)."""
    giver = await _user(sm, "+79910000071")
    taker = await _user(sm, "+79910000072", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    async with sm() as s, s.begin():
        await s.execute(update(Item).where(Item.id == item).values(status=ItemStatus.PENDING))
    r = await api.post(
        "/swipes/left",
        json={"item_id": item, "dwell_ms": 5000, "zoomed": True},
        headers=_auth(taker),
    )
    assert r.status_code == 204, r.text
    assert await _interactions(sm) == []  # труба C молчит
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:  # труба A молчит
        assert await test_redis.hgetall(feed_signal_service.DWELL_SUM_PENDING) == {}
        assert await test_redis.hgetall(feed_signal_service.ZOOM_PENDING) == {}
    finally:
        await test_redis.aclose()
    async with sm() as s:  # а сам скип — записан
        assert await s.scalar(select(func.count()).select_from(SwipeLeft)) == 1


# --- мастер-флаг §6 и разделение труб ----------------------------------------------------


async def test_flag_off_fields_accepted_and_silently_ignored(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Дефолт feed_signals_enabled=False: чеклист блокирует первый прод-сбор, не код (§6)."""
    giver = await _user(sm, "+79910000061")
    taker = await _user(sm, "+79910000062", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    r = await api.post(
        "/swipes/right",
        json={"item_id": item, "dwell_ms": 3000, "zoomed": True},
        headers=_auth(taker),
    )
    assert r.status_code == 204  # старый контракт свайпа не тронут
    assert await _interactions(sm) == []
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        assert not await test_redis.exists(feed_signal_service.DWELL_SUM_PENDING)
        assert not await test_redis.exists(feed_signal_service.ZOOM_PENDING)
    finally:
        await test_redis.aclose()
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(Favorite)) == 1  # свайп прошёл


async def test_raw_and_aggregate_flow_without_any_opt_in(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    """D-127 (owner 2026-08-28): основание договорное — труба C (сырьё) пишется ВСЕМ, никакого
    opt-in; труба A (анонимный item-агрегат) — как была, у всех."""
    giver = await _user(sm, "+79910000071")
    taker = await _user(sm, "+79910000072", opt_in=False)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    r = await api.post(
        "/swipes/right",
        json={"item_id": item, "dwell_ms": 4000, "zoomed": True},
        headers=_auth(taker),
    )
    assert r.status_code == 204
    rows = await _interactions(sm)
    assert len(rows) == 1 and rows[0].user_id == taker  # сырьё есть и без opt-in (D-127)
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        raw = await test_redis.hget(feed_signal_service.DWELL_SUM_PENDING, str(item))
        # аккаунт свежий и без сделок → демпфер §4.5 (feed_favorite_young_damp = 0.5)
        assert raw is not None and float(raw) == pytest.approx(2000.0)
        zoom = await test_redis.hget(feed_signal_service.ZOOM_PENDING, str(item))
        assert zoom is not None and float(zoom) == pytest.approx(0.5)
    finally:
        await test_redis.aclose()


async def test_flush_signals_lands_in_item_columns(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    giver = await _user(sm, "+79910000081")
    taker = await _user(sm, "+79910000082")
    # состарить аккаунт за порог feed_heal_young_hours → демпфер §4.5 не участвует (его вклад
    # проверяет test_no_opt_in_no_raw_but_anonymous_aggregate_flows)
    async with sm() as s, s.begin():
        await s.execute(
            update(User)
            .where(User.id == taker)
            .values(created_at=datetime.now(UTC) - timedelta(days=10))
        )
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    r = await api.post(
        "/swipes/right",
        json={"item_id": item, "dwell_ms": 4000, "zoomed": True},
        headers=_auth(taker),
    )
    assert r.status_code == 204
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s, s.begin():
            await flush_signals(s, test_redis)
        async with sm() as s:
            it = await s.get(Item, item)
            assert it is not None
            assert it.dwell_ms_sum == 4000
            assert it.dwell_samples == 1
            assert it.zoom_count == 1
        # повторный flush без новых свайпов — ничего не задваивает (pending снесён RENAME-swap)
        async with sm() as s, s.begin():
            await flush_signals(s, test_redis)
        async with sm() as s:
            it = await s.get(Item, item)
            assert it is not None and it.dwell_ms_sum == 4000
    finally:
        await test_redis.aclose()


async def test_flush_half_up_keeps_dampened_contribution(sm: async_sessionmaker) -> None:
    """Ревью 2026-08-28: банкирский round() (0.5 → 0) съедал демпфированные вклады §4.5 —
    одиночный zoom/dwell-замер молодого аккаунта (×0.5) за окно флаша инкрементил счётчик на
    НОЛЬ при нормально растущем dwell_ms_sum. floor(x + 0.5): 0.5 → 1."""
    giver = await _user(sm, "+79910000131")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await test_redis.hincrbyfloat(feed_signal_service.DWELL_SUM_PENDING, str(item), 2000.0)
        await test_redis.hincrbyfloat(feed_signal_service.DWELL_N_PENDING, str(item), 0.5)
        await test_redis.hincrbyfloat(feed_signal_service.ZOOM_PENDING, str(item), 0.5)
        async with sm() as s, s.begin():
            await flush_signals(s, test_redis)
        async with sm() as s:
            it = await s.get(Item, item)
            assert it is not None
            assert it.dwell_ms_sum == 2000
            assert it.dwell_samples == 1  # раньше round(0.5) = 0 — вклад пропадал
            assert it.zoom_count == 1
    finally:
        await test_redis.aclose()


# --- UNFAVORITE (§9 п.1) -----------------------------------------------------------------


async def test_unfavorite_writes_regret_trace_once(
    api: httpx.AsyncClient, sm: async_sessionmaker, signals_on: None
) -> None:
    giver = await _user(sm, "+79910000091")
    taker = await _user(sm, "+79910000092", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    assert (
        await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    ).status_code == 204
    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    rows = await _interactions(sm)
    assert [r.outcome for r in rows] == [InteractionOutcome.FAVORITE, InteractionOutcome.UNFAVORITE]
    assert rows[1].item_id == item and rows[1].dwell_ms is None
    # идемпотентный повтор DELETE следа не плодит
    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    assert len(await _interactions(sm)) == 2


# --- rate-limit (§4.4) -------------------------------------------------------------------


async def test_swipe_signal_rate_limit_gated_by_master_flag(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4.4 + ревью 2026-08-28: потолок выводится из write-amplification довеска, поэтому живёт
    ТОЛЬКО при включённом сборе. Флаг OFF (дефолт = прод до включения) → свайпы безлимитны, как
    с D-18 (старый APK без ветки 429 не должен ловить «Нет связи» на живой сети); флаг ON →
    429 с Retry-After."""
    monkeypatch.setattr(get_settings(), "swipe_signal_rate_per_min", 2)
    giver = await _user(sm, "+79910000101")
    taker = await _user(sm, "+79910000102")
    cid = await _category(sm)
    items = [await _item(sm, giver, cid) for _ in range(6)]
    # OFF: лимита нет — три свайпа подряд проходят (бюджет даже не расходуется).
    for iid in items[:3]:
        assert (
            await api.post("/swipes/left", json={"item_id": iid}, headers=_auth(taker))
        ).status_code == 204
    # ON: потолок включается вместе со сбором.
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    assert (
        await api.post("/swipes/left", json={"item_id": items[3]}, headers=_auth(taker))
    ).status_code == 204
    assert (
        await api.post("/swipes/right", json={"item_id": items[4]}, headers=_auth(taker))
    ).status_code == 204
    r = await api.post("/swipes/left", json={"item_id": items[5]}, headers=_auth(taker))
    assert r.status_code == 429
    assert "Retry-After" in r.headers


async def test_unfavorite_budget_cap_skips_trace_not_action(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ревью 2026-08-28: цикл POST/DELETE /favorites — единственный не-swipe путь записи в
    item_interactions, сидит под тем же потолком §4.4. Превышение НЕ ломает продукт: действие
    (unfavorite/re-add) проходит с 204, тихо выключается только запись следа UNFAVORITE."""
    monkeypatch.setattr(get_settings(), "swipe_signal_rate_per_min", 2)
    giver = await _user(sm, "+79910000111")
    taker = await _user(sm, "+79910000112", opt_in=True)
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    # Юнит бюджета №1 — сам свайп; №2 — DELETE, след пишется.
    assert (
        await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    ).status_code == 204
    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    rows = await _interactions(sm)
    assert [r.outcome for r in rows] == [InteractionOutcome.FAVORITE, InteractionOutcome.UNFAVORITE]
    # Потолок достигнут: re-add проходит (бюджет жжётся, но действие не гейтится)…
    assert (await api.post(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    # …и повторный DELETE тоже проходит, но следа больше НЕТ — телеметрия за потолком.
    assert (await api.delete(f"/favorites/{item}", headers=_auth(taker))).status_code == 204
    rows = await _interactions(sm)
    assert [r.outcome for r in rows] == [InteractionOutcome.FAVORITE, InteractionOutcome.UNFAVORITE]
    async with sm() as s:  # само действие сработало: избранное пусто
        assert await s.scalar(select(func.count()).select_from(Favorite)) == 0


# --- агрегат вкуса: только под opt-in + файрвол (§3.2/§6/§12.7) --------------------------


async def _raw(
    sm: async_sessionmaker,
    uid: int,
    *,
    outcome: InteractionOutcome,
    n: int = 1,
    dwell: int | None = None,
    zoomed: bool | None = None,
    age_days: int = 0,
    position: int | None = None,
    session_seq: int | None = None,
    category_key: str = "DRESSES_DRESSES",
    group_key: str = "DRESSES",
) -> None:
    ts = datetime.now(UTC) - timedelta(days=age_days)
    async with sm() as s, s.begin():
        for _ in range(n):
            s.add(
                ItemInteraction(
                    user_id=uid,
                    item_id=None,
                    category_key=category_key,
                    group_key=group_key,
                    outcome=outcome,
                    dwell_ms=dwell,
                    zoomed=zoomed,
                    position=position,
                    session_seq=session_seq,
                    created_at=ts,
                )
            )


async def test_taste_aggregate_builds_for_everyone(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """D-127 (owner 2026-08-28): профиль вкуса строится ВСЕМ (основание договорное, opt-in
    снят) — сырьё любого юзера попадает в инферированный вкус; математика Beta-сжатия прежняя."""
    first = await _user(sm, "+79910000111", opt_in=True)
    second = await _user(sm, "+79910000112", opt_in=False)  # поле мертво — на охват не влияет
    await _raw(sm, first, outcome=InteractionOutcome.FAVORITE, n=3, dwell=2000, zoomed=True)
    await _raw(sm, first, outcome=InteractionOutcome.SKIP, n=1)
    await _raw(sm, second, outcome=InteractionOutcome.FAVORITE, n=5)
    settings = get_settings()
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=settings)
    async with sm() as s:
        rows = (await s.scalars(select(UserCategoryTaste))).all()
    assert {r.user_id for r in rows} == {first, second}  # D-127: охват — все, у кого есть сырьё
    row = next(r for r in rows if r.user_id == first)
    assert row.category_key == "DRESSES_DRESSES"
    a, b = settings.taste_prior_alpha, settings.taste_prior_beta
    assert row.favorite_rate == pytest.approx((3 + a) / (4 + a + b))
    assert row.skip_rate == pytest.approx((1 + b) / (4 + a + b))
    assert row.sample_count == 4
    assert row.dwell_avg_ms == pytest.approx(2000.0)
    assert row.zoom_rate == pytest.approx(3 / 4)
    other = next(r for r in rows if r.user_id == second)
    assert other.sample_count == 5


async def test_seasonal_slice_outside_window_survives_recompute(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """§3.2: сырьё умирает в 90 дней, сезонный вкус живёт в агрегате — пересчёт не трогает
    срезы, которых нет в текущем окне."""
    uid = await _user(sm, "+79910000121", opt_in=True)
    now = datetime.now(UTC)
    # Последний ЗАКОНЧИВШИЙСЯ заход сезона на два шага назад: не текущий и не тот, что ещё
    # пересчитывается в дни заморозки (SEAS).
    other_season, other_year = TasteSeason.of(now).previous(TasteSeason.year_of(now))
    other_season, other_year = other_season.previous(other_year)
    async with sm() as s, s.begin():
        s.add(
            UserCategoryTaste(
                user_id=uid,
                category_key="TOPS_SWEATERS",
                season=other_season,
                season_year=other_year,
                group_key="TOPS",
                favorite_rate=0.8,
                skip_rate=0.2,
                sample_count=12,
                zoom_rate=0.0,
            )
        )
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=2)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        rows = (await s.scalars(select(UserCategoryTaste))).all()
    seasons = {(r.category_key, r.season) for r in rows}
    assert ("TOPS_SWEATERS", other_season) in seasons  # зимняя память жива
    assert any(cat == "DRESSES_DRESSES" for cat, _ in seasons)


# --- лесенка §12.3 (включая сторно) ------------------------------------------------------


async def test_deep_outcome_ladder_with_storno(sm: async_sessionmaker, signals_on: None) -> None:
    giver = await _user(sm, "+79910000131")
    taker = await _user(sm, "+79910000132", opt_in=True)
    cid = await _category(sm)
    now = datetime.now(UTC)
    items = [await _item(sm, giver, cid) for _ in range(6)]

    async with sm() as s, s.begin():
        # i0: favorite + живая заявка → REQUESTED (+3)
        s.add(Favorite(user_id=taker, item_id=items[0]))
        s.add(Deal(item_id=items[0], giver_id=giver, receiver_id=taker))
        # i1: COMPLETED (+6) — терминал СДЕЛКИ, не HANDED_OVER (это статус вещи)
        s.add(
            Deal(
                item_id=items[1],
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.COMPLETED,
                accepted_at=now,
                settled_at=now,
            )
        )
        # i2: COMPLETED + в гардероб (FEED_ITEM) → WARDROBE (+8)
        s.add(
            Deal(
                item_id=items[2],
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.COMPLETED,
                accepted_at=now,
                settled_at=now,
            )
        )
        s.add(
            WardrobeItem(
                user_id=taker,
                source_type=WardrobeSourceType.FEED_ITEM,
                item_id=items[2],
                original_photo_key="wardrobe/x.jpg",
            )
        )
        # i3: favorite + отказ ПОСЛЕ AGREED руками получательницы → СТОРНО: −2, а не +1 и не +3−2
        s.add(Favorite(user_id=taker, item_id=items[3]))
        s.add(
            Deal(
                item_id=items[3],
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.CANCELLED,
                accepted_at=now,
                cancelled_at=now,
                cancelled_by=taker,
            )
        )
        # i4: отмена ДАРИТЕЛЕМ после AGREED — вкус получательницы не характеризует → REQUESTED +3
        s.add(
            Deal(
                item_id=items[4],
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.CANCELLED,
                accepted_at=now,
                cancelled_at=now,
                cancelled_by=giver,
            )
        )
        # i5: спор → −1 (про экземпляр, не про категорию)
        s.add(
            Deal(
                item_id=items[5],
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.DISPUTED,
                accepted_at=now,
                disputed_at=now,
            )
        )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        rows = (await s.scalars(select(UserCategoryTaste))).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.ladder_requested == 2  # i0 + i4
    assert row.ladder_completed == 1  # i1
    assert row.ladder_wardrobe == 1  # i2
    assert row.ladder_cancelled == 1  # i3 (сторно съело и favorite-якорь пары)
    assert row.ladder_disputed == 1  # i5
    assert row.ladder_favorited == 0  # все пары ушли глубже
    # свежие события: затухание ≈ 1 → 3 + 6 + 8 − 2 + 3 − 1 = 17
    assert row.taste_score == pytest.approx(17.0, rel=1e-3)


# --- ретеншн (§3.3 + §12.1 legal), батчами -----------------------------------------------


async def test_position_null_after_14_days_batched(
    sm: async_sessionmaker, signals_on: None
) -> None:
    uid = await _user(sm, "+79910000141", opt_in=True)
    await _raw(
        sm, uid, outcome=InteractionOutcome.SKIP, n=3, age_days=20, position=4, session_seq=9
    )
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=1, age_days=1, position=5, session_seq=2)
    # batch=2 < 3 старых строк → цикл обязан пройти минимум дважды (образец purge_chats)
    nulled = await null_stale_positions(sm, days=14, batch=2)
    assert nulled == 3
    rows = await _interactions(sm)
    assert len(rows) == 4  # строки живут свои 90 — NULL-ится только позиционное
    old = [r for r in rows if r.position is None]
    assert len(old) == 3 and all(r.session_seq is None for r in old)
    fresh = [r for r in rows if r.position is not None]
    assert len(fresh) == 1 and fresh[0].session_seq == 2
    assert await null_stale_positions(sm, days=14, batch=2) == 0  # идемпотентно


async def test_purge_after_90_days_batched(sm: async_sessionmaker, signals_on: None) -> None:
    uid = await _user(sm, "+79910000151", opt_in=True)
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=3, age_days=100)
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=2, age_days=10)
    purged = await purge_item_interactions(sm, days=90, batch=2)  # batch < объёма → цикл
    assert purged == 3
    rows = await _interactions(sm)
    assert len(rows) == 2 and all(r.outcome == InteractionOutcome.FAVORITE for r in rows)
    assert await purge_item_interactions(sm, days=90, batch=2) == 0


# --- COEC-baseline (§12.1) ---------------------------------------------------------------


async def test_coec_baseline_no_longer_reads_darom(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Волна 2 (`04-feed-vertical-signals.md` §3 п. 12): кривая усталости считается по ε-показам
    ленты магазинов (`test_shop_vertical_signals`). Журнал Даром в неё больше не идёт, а без
    данных прежние значения в Valkey не трогаются."""
    uid = await _user(sm, "+79910000161", opt_in=True)
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=2, session_seq=3)
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=2, session_seq=9)
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await test_redis.delete(COEC_BASELINE_KEY)
        await test_redis.hset(COEC_BASELINE_KEY, mapping={"n:1_10": "400", "rate:1_10": "0.3"})
        async with sm() as s:
            out = await compute_coec_baseline(s, test_redis)
        data = await test_redis.hgetall(COEC_BASELINE_KEY)
    finally:
        await test_redis.aclose()
    assert out == {"coec_rows": 0, "coec_buckets": 0}
    assert data == {"n:1_10": "400", "rate:1_10": "0.3"}


# --- мастер-флаг держит ОБЕ половины петли (гейт-прогон 2026-08-30) ----------------------


async def test_nightly_recompute_is_gated_by_master_flag(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HIGH: слова `feed_signals_enabled` в `workers/feed_signals.py` не было ВОВСЕ, а крон
    зарегистрирован безусловно — и профиль вкуса строился всем даже при выключенном сборе.

    Дырявило это ровно потому, что пересчёт берёт исходники НЕ из сырья: `favorites`, `deals` и
    `wardrobe_items` наполняются продуктом независимо от флага. Поэтому сцена теста — готовое
    сырьё И живая завершённая сделка: при OFF ни одной строки `user_category_taste` появиться не
    должно, при ON — должна.
    """
    giver = await _user(sm, "+79910000171")
    taker = await _user(sm, "+79910000172")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    now = datetime.now(UTC)
    await _raw(sm, taker, outcome=InteractionOutcome.FAVORITE, n=2)
    async with sm() as s, s.begin():
        s.add(Favorite(user_id=taker, item_id=item))
        s.add(
            Deal(
                item_id=item,
                giver_id=giver,
                receiver_id=taker,
                status=DealStatus.COMPLETED,
                accepted_at=now,
                settled_at=now,
            )
        )
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", False)
    monkeypatch.setattr("app.workers.feed_signals.SessionFactory", sm)

    out = await recompute_taste_profiles({})

    assert out == {
        "taste_upserted": 0,
        "profile_rows": 0,
        "positions_nulled": 0,
        "interactions_purged": 0,
    }
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 0
        assert await s.scalar(select(func.count()).select_from(ItemInteraction)) == 2  # сырьё цело

    # Тот же вход при ВКЛЮЧЁННОМ флаге — профиль появляется (иначе тест зелен по любой причине).
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    assert (await recompute_taste_profiles({}))["taste_upserted"] > 0
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) > 0


async def test_deleted_account_drops_out_of_taste_scope(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """HIGH: `_opted_users_subq` был голым `select(User.id)` и его докстринг обещал, что
    «удаление аккаунта чистит и так, CASCADE». Удаление МЯГКОЕ — CASCADE не срабатывает, и
    профиль ушедшего не только переживал удаление, но и обновлялся каждую ночь.

    Теперь охват — только живые, а первый шаг пересчёта сносит агрегат выпавших: удалившийся
    теряет профиль на ПЕРВОМ же ночном прогоне, не дожидаясь grace ретеншна."""
    gone = await _user(sm, "+79910000181")
    alive = await _user(sm, "+79910000182")
    await _raw(sm, gone, outcome=InteractionOutcome.FAVORITE, n=3)
    await _raw(sm, alive, outcome=InteractionOutcome.FAVORITE, n=3)
    settings = get_settings()
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=settings)
    async with sm() as s:
        assert {r.user_id for r in (await s.scalars(select(UserCategoryTaste))).all()} == {
            gone,
            alive,
        }
    async with sm() as s, s.begin():
        u = await s.get(User, gone)
        assert u is not None
        u.deleted_at = datetime.now(UTC)

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=settings)

    async with sm() as s:
        rows = (await s.scalars(select(UserCategoryTaste))).all()
    assert {r.user_id for r in rows} == {alive}  # профиль ушедшей снесён, живой цел


# --- одна голова alembic -----------------------------------------------------------------


def test_alembic_single_head() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config("alembic.ini")
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"ожидалась одна голова alembic, найдено: {heads}"


# ── Лесенка ленты магазинов (21-feed-personalisation §4, построена 23.09) ─────────────────────


async def _shop_product(sm: async_sessionmaker, category_key: str = "DRESSES_DRESSES") -> int:
    """Магазин с одним товаром нужной категории."""
    from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
    from app.models.shop import ShopProduct, ShopStore

    async with sm() as s, s.begin():
        store = await s.scalar(select(ShopStore).limit(1))
        if store is None:
            store = ShopStore(
                connector_key="admitad_finn_flare",
                network=ShopNetwork.ADMITAD,
                external_id="115422",
                name="Магазин",
                placement=ShopPlacement.MAIN,
                ready_for_feed=True,
            )
            s.add(store)
            await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key=f"p{datetime.now(UTC).timestamp()}",
            title="Платье",
            category_key=category_key,
            price=2990,
            pictures=[],
            out_url="https://ad.example/g/x/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        s.add(p)
        await s.flush()
        return p.id


async def test_shop_signals_feed_the_same_taste_profile_with_smaller_weights(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Владелец 22.09: «вкус ОДИН общий на обе ленты, действия в магазинах с меньшим весом».

    До 23.09 лента магазинов вкус только ЧИТАЛА: сердце и скип по товарам никуда не попадали, и
    профиль рос исключительно от действий в Даром. Теперь сигналы магазинов попадают в тот же
    `taste_score` — сердце +1, скип −0.5, гардероб +2 — но не трогают счётчики лесенки Даром
    (`ladder_*` называют стадии сделки, которых у товара не бывает) и доли решений.
    """
    from app.models.shop import ShopFavorite, ShopSwipeLeft

    uid = await _user(sm, "+79910000301", opt_in=True)
    await _category(sm)
    liked = await _shop_product(sm)
    skipped = await _shop_product(sm)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=liked, saved_price=2990))
        s.add(
            ShopSwipeLeft(
                user_id=uid, product_id=skipped, until=datetime.now(UTC) + timedelta(days=7)
            )
        )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        rows = (
            await s.scalars(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        ).all()
    assert len(rows) == 1
    row = rows[0]
    # +1 за сердце, −0.5 за скип, затухание за сегодняшний день ≈ 1.
    assert row.taste_score == pytest.approx(0.5, abs=0.02)
    assert row.category_key == "DRESSES_DRESSES" and row.group_key == "DRESSES"
    # Счётчики Даром не тронуты: у товара нет ни заявки, ни сделки.
    assert (row.ladder_favorited, row.ladder_requested, row.ladder_completed) == (0, 0, 0)
    assert row.sample_count == 0, "доли решений считаются только по сырью Даром"


async def test_shop_wardrobe_beats_heart_and_skip(sm: async_sessionmaker, signals_on: None) -> None:
    """Товар в гардеробе — самая глубокая стадия из доступных ленте магазинов (сделки там нет):
    +2 вместо +1 за сердце, и один товар считается один раз, а не дважды."""
    from app.models.enums import WardrobeSourceType
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79910000302", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.SHOP_PRODUCT,
                shop_product_id=pid,
                original_photo_key="wardrobe/x.jpg",
            )
        )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
    assert row is not None
    assert row.taste_score == pytest.approx(2.0, abs=0.02), "гардероб, а не гардероб + сердце"


# ── Фаза B (D-0.49, 21-feed-personalisation §3а.1, построена 23.09): уход +4 и вкус по магазину ──


async def _store_of(sm: async_sessionmaker, product_id: int) -> int:
    from app.models.shop import ShopProduct

    async with sm() as s:
        store_id = await s.scalar(select(ShopProduct.store_id).where(ShopProduct.id == product_id))
    assert store_id is not None
    return int(store_id)


async def test_shop_out_intent_is_the_deepest_shop_stage(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Уход в магазин +4 перебивает гардероб (+2), сердце (+1) и скип (−0.5): одна пара — один
    вес, повторный уход к тому же товару пару не удваивает. Категория — снимок с намерения.
    Та же пара суммой по магазину даёт `user_store_taste` = 4."""
    from app.models.enums import WardrobeSourceType
    from app.models.shop import ShopFavorite, ShopSwipeLeft
    from app.models.shop_out_intent import ShopOutIntent, product_token
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910000303", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
        s.add(
            ShopSwipeLeft(user_id=uid, product_id=pid, until=datetime.now(UTC) + timedelta(days=7))
        )
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.SHOP_PRODUCT,
                shop_product_id=pid,
                original_photo_key="wardrobe/x.jpg",
            )
        )
        # M-1 (24.09): у намерения нет товара, только HMAC-токен пары — склейка с сердцем, скипом
        # и гардеробом того же товара обязана пройти через него.
        token = product_token(get_settings().jwt_secret, user_id=uid, product_id=pid)
        for _ in range(2):
            s.add(
                ShopOutIntent(
                    user_id=uid,
                    product_token=token,
                    store_id=store_id,
                    category_key="DRESSES_DRESSES",
                )
            )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        store_rows = (await s.scalars(select(UserStoreTaste))).all()
    assert row is not None
    assert row.taste_score == pytest.approx(4.0, abs=0.02), "уход, а не сумма стадий"
    assert row.category_key == "DRESSES_DRESSES"
    assert [(r.user_id, r.store_id) for r in store_rows] == [(uid, store_id)]
    assert store_rows[0].taste_score == pytest.approx(4.0, abs=0.02)


async def test_intent_survives_product_removal_via_its_snapshot(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Карточку сняли, а намерение своей категории и магазина (и токена пары) не теряет —
    снимок на то и снимок. Без него чистка каталога стирала бы самый сильный сигнал."""
    from app.models.shop import ShopProduct
    from app.models.shop_out_intent import ShopOutIntent, product_token
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910000304", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    token = product_token(get_settings().jwt_secret, user_id=uid, product_id=pid)
    async with sm() as s, s.begin():
        s.add(
            ShopOutIntent(
                user_id=uid, product_token=token, store_id=store_id, category_key="DRESSES_DRESSES"
            )
        )
    async with sm() as s, s.begin():
        await s.execute(ShopProduct.__table__.delete().where(ShopProduct.id == pid))
    async with sm() as s:
        intent = await s.scalar(select(ShopOutIntent).where(ShopOutIntent.user_id == uid))
    assert intent is not None and intent.product_token == token and intent.store_id == store_id

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        store_row = await s.scalar(select(UserStoreTaste).where(UserStoreTaste.user_id == uid))
    assert row is not None and row.taste_score == pytest.approx(4.0, abs=0.02)
    assert store_row is not None and store_row.store_id == store_id


async def test_store_taste_sums_by_store_and_drops_deleted(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """`user_store_taste`: Σ по парам магазина (сердце +1, скип −0.5 → 0.5). Удалившийся выпадает
    из охвата лесенок МАГАЗИНОВ: строка сносится на первом же пересчёте (выключателя «не
    подстраивать» нет — владелец 23.09, D-0.49; удаление аккаунта — единственный выход)."""
    from app.models.shop import ShopFavorite, ShopSwipeLeft
    from app.models.user_store_taste import UserStoreTaste

    alive = await _user(sm, "+79910000305", opt_in=True)
    gone = await _user(sm, "+79910000307", opt_in=True)
    await _category(sm)  # FK `shop_products.category_key`
    liked = await _shop_product(sm)
    skipped = await _shop_product(sm)
    store_id = await _store_of(sm, liked)
    async with sm() as s, s.begin():
        for uid in (alive, gone):
            s.add(ShopFavorite(user_id=uid, product_id=liked, saved_price=2990))
            s.add(
                ShopSwipeLeft(
                    user_id=uid, product_id=skipped, until=datetime.now(UTC) + timedelta(days=7)
                )
            )

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_taste = (await s.scalars(select(UserStoreTaste))).all()
    rows = {(r.user_id, r.store_id): r.taste_score for r in store_taste}
    assert set(rows) == {(alive, store_id), (gone, store_id)}
    assert all(v == pytest.approx(0.5, abs=0.02) for v in rows.values()), rows

    async with sm() as s, s.begin():
        u_gone = await s.get(User, gone)
        assert u_gone is not None
        u_gone.deleted_at = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_users = {r.user_id for r in (await s.scalars(select(UserStoreTaste))).all()}
        taste = {
            r.user_id: r.taste_score for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
    assert store_users == {alive}, "удаление выводит из охвата лесенок магазинов"
    assert taste[alive] == pytest.approx(0.5, abs=0.02)
    assert gone not in taste


# ── План ленты 25.09: M16/L30 (ночная джоба), H5 (вкус долей), SEAS (сезоны), M14 (фильтр) ──


def _lift(row: UserCategoryTaste) -> float:
    """lift = log2((p + m)/(ê + m)) — как его берёт лента (`shop_service._lift_t`)."""
    m = get_settings().taste_lift_m
    return math.log2((row.p + m) / (row.e_hat + m))


async def _taste_t(
    sm: async_sessionmaker, uid: int, now: datetime, lane: TasteLane = TasteLane.ADULT
) -> dict[str, float]:
    """То, что лента Shop прибавит к скору (÷ `shop_w_taste`): T(n)·clip(lift, ±1) по атомику."""
    from app.services import shop_service

    async with sm() as s:
        q = shop_service._taste_subquery(uid, get_settings(), now, lane=lane)
        return {k: float(t) for k, t in (await s.execute(select(q))).all()}


async def _shop_decisions(
    sm: async_sessionmaker,
    uid: int,
    category_key: str,
    *,
    hearts: int = 0,
    skips: int = 0,
    filtered: bool | None = None,
    branch: str | None = None,
) -> list[int]:
    """Товары категории: `hearts` сохранённых и `skips` скрытых этим человеком."""
    from app.models.shop import ShopFavorite, ShopProduct, ShopSwipeLeft

    ids = [await _shop_product(sm, category_key) for _ in range(hearts + skips)]
    async with sm() as s, s.begin():
        if branch is not None:
            await s.execute(
                update(ShopProduct).where(ShopProduct.id.in_(ids)).values(attrs={"branch": branch})
            )
        for i, pid in enumerate(ids):
            if i < hearts:
                s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
            else:
                s.add(
                    ShopSwipeLeft(
                        user_id=uid,
                        product_id=pid,
                        until=datetime.now(UTC) + timedelta(days=7),
                        filtered=filtered,
                    )
                )
    return ids


async def test_m16_nightly_upsert_survives_5000_slices(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """M16: одним INSERT апсерт срезов падал уже на 2048 (23 колонки × 2048 > 32 767 параметров
    asyncpg), и вместе с ним откатывался вкус по магазину. Батчи по 1000 держат 5000 срезов."""
    uids = [await _user(sm, f"+7991000200{i}") for i in range(5)]
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add_all(
            [
                ItemInteraction(
                    user_id=uid,
                    item_id=None,
                    category_key=f"CAT_{j:04d}",
                    group_key="TOPS",
                    outcome=InteractionOutcome.FAVORITE if j % 3 else InteractionOutcome.SKIP,
                    created_at=now - timedelta(minutes=j % 60),
                )
                for uid in uids
                for j in range(1000)
            ]
        )
    async with sm() as s, s.begin():
        written = await recompute_taste(s, settings=get_settings())
    assert written == 5000
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 5000
    # Повторный пересчёт идемпотентен: живой заход собирается заново, дублей нет.
    async with sm() as s, s.begin():
        assert await recompute_taste(s, settings=get_settings()) == 5000
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 5000


def test_m16_batches_shrink_with_row_width() -> None:
    """M16: 1000 строк — потолок, а не константа. Добавь в срез ещё колонок, и 1000 строк × 40
    колонок снова вышли бы за 32 767 параметров; батч обязан сжаться по ширине строки."""
    from app.workers.feed_signals import _batches

    narrow = _batches([{"a": 1, "b": 2}] * 2500)
    assert [len(b) for b in narrow] == [1000, 1000, 500]
    wide = _batches([{f"c{i}": 0 for i in range(40)}] * 2000)
    assert all(len(b) * 40 <= 32_767 for b in wide)
    assert sum(len(b) for b in wide) == 2000
    assert _batches([]) == []


async def test_m16_retention_runs_even_when_recompute_crashes(
    sm: async_sessionmaker, signals_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M16: ретеншн шёл ПОСЛЕ пересчёта той же джобы, и падение апсерта отменяло обнуление позиций
    (14 дней) и чистку сырья (90 дней) — сроки legal. Теперь они в `finally`: джоба красная, но
    ПД вычищены."""
    from app.workers import feed_signals

    uid = await _user(sm, "+79910002101")
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=3, age_days=100)
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=2, age_days=20, position=4)
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=1, age_days=1, position=2)
    # Падение настоящее, как на проде до правки: 1500 срезов одним INSERT (батчи выключены) —
    # 1500 × 23 параметров > 32 767, asyncpg отказывает, транзакция пересчёта откатывается.
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add_all(
            [
                ItemInteraction(
                    user_id=uid,
                    item_id=None,
                    category_key=f"CAT_{j:04d}",
                    group_key="TOPS",
                    outcome=InteractionOutcome.FAVORITE,
                    created_at=now - timedelta(minutes=1),
                )
                for j in range(1500)
            ]
        )
    monkeypatch.setattr(feed_signals, "_batches", lambda rows: [rows] if rows else [])
    monkeypatch.setattr(feed_signals, "SessionFactory", sm)
    with pytest.raises(Exception, match="32767"):
        await recompute_taste_profiles({})

    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 0
    rows = [r for r in await _interactions(sm) if not r.category_key.startswith("CAT_")]
    assert len(rows) == 3, "сырьё старше 90 дней снесено, несмотря на падение пересчёта"
    assert sorted(r.position for r in rows if r.position is not None) == [2]
    assert sum(1 for r in rows if r.position is None) == 2, "позиции старше 14 дней обнулены"

    # И обратная сторона: с батчами тот же объём проходит, срезы на месте.
    monkeypatch.undo()
    async with sm() as s, s.begin():
        assert await recompute_taste(s, settings=get_settings()) > 1500


async def test_l30_missing_flag_in_worker_env_is_logged_loudly(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """L30: Coolify задаёт переменные backend и worker раздельно. Не заданный у воркера
    `FEED_SIGNALS_ENABLED` молча равен False — ни вкуса, ни ретеншна. Такой случай — ошибка в
    логе джобы; явно выключенный флаг — нет (это решение, а не забытая переменная)."""
    monkeypatch.setattr("app.workers.feed_signals.SessionFactory", sm)
    missing = get_settings().model_copy(update={"feed_signals_enabled": False})
    missing.__pydantic_fields_set__.discard("feed_signals_enabled")
    monkeypatch.setattr("app.workers.feed_signals.get_settings", lambda: missing)
    with caplog.at_level(logging.ERROR, logger="app.workers.feed_signals"):
        out = await recompute_taste_profiles({})
    assert out == {
        "taste_upserted": 0,
        "profile_rows": 0,
        "positions_nulled": 0,
        "interactions_purged": 0,
    }
    assert any("FEED_SIGNALS_ENABLED" in r.getMessage() for r in caplog.records)

    caplog.clear()
    explicit = get_settings().model_copy(update={"feed_signals_enabled": False})
    explicit.__pydantic_fields_set__.add("feed_signals_enabled")
    monkeypatch.setattr("app.workers.feed_signals.get_settings", lambda: explicit)
    with caplog.at_level(logging.ERROR, logger="app.workers.feed_signals"):
        await recompute_taste_profiles({})
    assert not caplog.records


async def test_retention_runs_with_flag_off_and_reports_overdue(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Ревью 25.09 (L30/M16): флаг держит только пересчёт вкуса. Сырьё, записанное когда-то при
    включённом сборе, при выключенном (или забытом у воркера) флаге всё равно уходит в срок, а
    просрочка ретеншна попадает в лог с датой самой старой строки — это факт для D-152."""
    uid = await _user(sm, "+79910002102")
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=2, age_days=100)
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=1, age_days=30, position=3)
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=1, age_days=1, position=1)
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", False)
    monkeypatch.setattr("app.workers.feed_signals.SessionFactory", sm)

    with caplog.at_level(logging.WARNING, logger="app.workers.feed_signals"):
        out = await recompute_taste_profiles({})

    assert out["taste_upserted"] == 0, "вкус при выключенном флаге не строится"
    assert out["interactions_purged"] == 2
    assert out["positions_nulled"] == 1
    rows = await _interactions(sm)
    assert sorted(r.position for r in rows if r.position is not None) == [1]
    overdue = [r.getMessage() for r in caplog.records if "просрочка" in r.getMessage()]
    assert any(m.startswith("feed-signals: позиции") for m in overdue), overdue
    assert any(m.startswith("feed-signals: сырьё") for m in overdue), overdue
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 0

    # Второй прогон: просроченного больше нет — и в логе тишина (штатный хвост не шумит).
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.workers.feed_signals"):
        await recompute_taste_profiles({})
    assert not [r for r in caplog.records if "просрочка" in r.getMessage()]


async def test_h5_six_hearts_of_thirty_at_base_rate_is_neutral(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """H5: 6 сердец из 30 показов при её обычной доле 0,2 — это НЕ нелюбовь. Сумма «+1 / −0,5»
    давала −6 (и лента уводила от того, что она сохраняет); доля против базы даёт ≈0."""
    uid = await _user(sm, "+79910002201")
    await _category(sm)
    await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=6, skips=24)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
    assert row is not None
    assert row.taste_score == pytest.approx(-6.0, abs=0.05), "legacy-сумма та же, что до правки"
    assert (row.p, row.e, row.n) == pytest.approx((6.0, 30.0, 30.0), abs=0.01)
    assert row.e_hat == pytest.approx(6.0, abs=0.05), "ожидание = 30 показов × база 0,2"
    assert abs(_lift(row)) < 0.1
    assert abs((await _taste_t(sm, uid, now))["DRESSES_DRESSES"]) < 0.1


async def test_h5_many_skips_are_negative_but_capped_and_unseen_is_zero(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """H5: 50 скипов категории — вкус отрицательный, но не глубже потолка (клип ±1 × доверие);
    ни разу не показанная категория — 0 (строки нет), а не «выше пролистанной суммой»."""
    uid = await _user(sm, "+79910002202")
    await _category(sm)
    await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    await _shop_decisions(sm, uid, "TOPS_TSHIRTS", hearts=10)
    await _shop_decisions(sm, uid, "DRESSES_DRESSES", skips=50)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    t = await _taste_t(sm, uid, now)
    trust = 50 / (50 + get_settings().taste_trust_k)
    assert -1.0 <= t["DRESSES_DRESSES"] < 0
    assert t["DRESSES_DRESSES"] == pytest.approx(-trust, abs=0.01), "упёрлось в клип −1"
    assert t["TOPS_TSHIRTS"] > 0.5
    assert "BOTTOMS_JEANS" not in t


async def test_h5_lanes_isolate_kids_shop_from_adult(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """K-LEAK в таблицах вкуса: сердца на детских товарах (ветка kids) пишут линию KIDS_SHOP — и
    срез атомика, и вкус по магазину. Взрослая лента их не видит, детская видит."""
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910002203")
    await _category(sm, key="KIDS_TOPS", group="KIDS")
    await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    await _shop_decisions(sm, uid, "KIDS_TOPS", hearts=10, branch="kids")
    await _shop_decisions(sm, uid, "TOPS_TSHIRTS", skips=10)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        lanes = {
            (r.category_key, r.lane) for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
        store_lanes = {r.lane for r in (await s.scalars(select(UserStoreTaste))).all()}
    assert lanes == {("KIDS_TOPS", TasteLane.KIDS_SHOP), ("TOPS_TSHIRTS", TasteLane.ADULT)}
    assert store_lanes == {TasteLane.KIDS_SHOP, TasteLane.ADULT}
    adult = await _taste_t(sm, uid, now)
    kids = await _taste_t(sm, uid, now, TasteLane.KIDS_SHOP)
    assert "KIDS_TOPS" not in adult and "TOPS_TSHIRTS" not in kids
    assert "KIDS_TOPS" in kids


async def test_m14_skips_under_active_filter_weigh_half(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """M14: под фильтром «Низ» она листает низ — лента не должна выучить «низ не нравится» так же
    сильно, как от свободной ленты. Скип под фильтром весит `taste_filtered_skip_w` = 0,5."""
    await _category(sm)
    await _category(sm, key="BOTTOMS_JEANS", group="BOTTOMS")
    free = await _user(sm, "+79910002301")
    under_filter = await _user(sm, "+79910002302")
    for uid, filtered in ((free, False), (under_filter, True)):
        await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=5)
        await _shop_decisions(sm, uid, "BOTTOMS_JEANS", skips=20, filtered=filtered)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        rows = {
            r.user_id: r
            for r in (
                await s.scalars(
                    select(UserCategoryTaste).where(
                        UserCategoryTaste.category_key == "BOTTOMS_JEANS"
                    )
                )
            ).all()
        }
    assert rows[under_filter].e == pytest.approx(rows[free].e * 0.5, rel=0.01)
    assert rows[under_filter].n == pytest.approx(rows[free].n * 0.5, rel=0.01)
    t_free = (await _taste_t(sm, free, now))["BOTTOMS_JEANS"]
    t_filter = (await _taste_t(sm, under_filter, now))["BOTTOMS_JEANS"]
    assert t_free < t_filter < 0


def _seas_row(
    uid: int, key: str, season: TasteSeason, year: int, p: float, e_hat: float, n: float
) -> UserCategoryTaste:
    return UserCategoryTaste(
        user_id=uid,
        category_key=key,
        season=season,
        season_year=year,
        group_key=key.split("_")[0],
        favorite_rate=0.0,
        skip_rate=0.0,
        zoom_rate=0.0,
        p=p,
        e=n,
        e_hat=e_hat,
        n=n,
    )


async def test_seas_december_first_keeps_winter_memory_and_autumn_without_cliff(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """SEAS, срок 01.12: (1) прошлогодняя зимняя память не затирается первыми днями новой зимы;
    (2) осенний вкус в ночь на 1 декабря не падает скачком ×0,3, а гаснет плавно; (3) срез осени
    после заморозки не подъедается ретеншном сырья (раньше — до ≈0,125); (4) заходы старше
    прошлогоднего того же сезона удаляются как мёртвые."""
    uid = await _user(sm, "+79910002401")
    nov30 = datetime(2026, 11, 30, 3, 20, tzinfo=UTC)
    dec1 = datetime(2026, 12, 1, 3, 20, tzinfo=UTC)
    # Осень 2026 по неделям сентября–ноября: платья — 9 лайков из 12, футболки — одни скипы.
    async with sm() as s, s.begin():
        for i in range(12):
            s.add(
                ItemInteraction(
                    user_id=uid,
                    item_id=None,
                    category_key="DRESSES_DRESSES",
                    group_key="DRESSES",
                    outcome=InteractionOutcome.FAVORITE if i % 4 else InteractionOutcome.SKIP,
                    created_at=datetime(2026, 9, 2, tzinfo=UTC) + timedelta(days=7 * i),
                )
            )
            s.add(
                ItemInteraction(
                    user_id=uid,
                    item_id=None,
                    category_key="TOPS_TSHIRTS",
                    group_key="TOPS",
                    outcome=InteractionOutcome.SKIP,
                    created_at=datetime(2026, 9, 3, tzinfo=UTC) + timedelta(days=7 * i),
                )
            )
        # Прошлогодняя зима: пальто любит (память, сырья давно нет) + мёртвая осень 2025.
        s.add(_seas_row(uid, "OUTERWEAR_COATS", TasteSeason.WINTER, 2025, 8.0, 2.0, 10.0))
        s.add(_seas_row(uid, "OUTERWEAR_COATS", TasteSeason.AUTUMN, 2025, 1.0, 0.2, 1.0))

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=nov30)
    before = await _taste_t(sm, uid, nov30)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=dec1)
    after = await _taste_t(sm, uid, dec1)

    async with sm() as s:
        rows = {
            (r.category_key, r.season, r.season_year): r
            for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
    winter = rows[("OUTERWEAR_COATS", TasteSeason.WINTER, 2025)]
    assert (winter.p, winter.e_hat, winter.n) == (8.0, 2.0, 10.0), "зимняя память цела"
    assert ("OUTERWEAR_COATS", TasteSeason.AUTUMN, 2025) not in rows, "мёртвый срез удалён"
    autumn = rows[("DRESSES_DRESSES", TasteSeason.AUTUMN, 2026)]
    assert autumn.p > 0

    # (2) Никакого обрыва ×0,3: осенний вкус 1 декабря почти тот же, что 30 ноября.
    assert before["DRESSES_DRESSES"] > 0.1 and before["TOPS_TSHIRTS"] < -0.1
    assert after["DRESSES_DRESSES"] == pytest.approx(before["DRESSES_DRESSES"], rel=0.05)
    assert after["TOPS_TSHIRTS"] == pytest.approx(before["TOPS_TSHIRTS"], rel=0.05)
    assert after["OUTERWEAR_COATS"] > 0.5, "в свой сезон зимняя память весит полностью"
    assert after["OUTERWEAR_COATS"] > before["OUTERWEAR_COATS"]
    # Через месяц осень гаснет до веса межсезонья, но не в ноль.
    jan5 = datetime(2027, 1, 5, 3, 20, tzinfo=UTC)
    later = await _taste_t(sm, uid, jan5)
    assert 0 < later["DRESSES_DRESSES"] < before["DRESSES_DRESSES"] * 0.8

    # (3) После заморозки осень не подъедается: к 20 января сентябрьского сырья в окне нет.
    jan20 = datetime(2027, 1, 20, 3, 20, tzinfo=UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=jan20)
    async with sm() as s:
        frozen = await s.scalar(
            select(UserCategoryTaste).where(
                UserCategoryTaste.category_key == "DRESSES_DRESSES",
                UserCategoryTaste.season == TasteSeason.AUTUMN,
                UserCategoryTaste.season_year == 2026,
            )
        )
    assert frozen is not None
    assert (frozen.p, frozen.e, frozen.e_hat, frozen.n) == pytest.approx(
        (autumn.p, autumn.e, autumn.e_hat, autumn.n)
    )


async def test_seas_unhearted_only_signal_leaves_no_slice(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """SEAS (LOW аудита): срезы только апсертились, и снятое сердце — единственный сигнал
    категории — оставляло плюс навсегда. Живой заход теперь собирается целиком: сигнала нет —
    среза нет."""
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79910002402")
    await _category(sm)
    (pid,) = await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=1)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 1
    async with sm() as s, s.begin():
        await s.execute(ShopFavorite.__table__.delete().where(ShopFavorite.product_id == pid))
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 0


async def test_seas_repeat_shop_skip_refreshes_its_time(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """SEAS (LOW аудита): повторный скип двигал только срок скрытия, а время отказа оставалось от
    первого скипа — ночной вкус гасил свежий отказ как месячной давности."""
    from app.models.shop import ShopSwipeLeft
    from app.services import shop_service

    uid = await _user(sm, "+79910002403")
    await _category(sm)
    pid = await _shop_product(sm)
    old = datetime.now(UTC) - timedelta(days=40)
    async with sm() as s, s.begin():
        s.add(ShopSwipeLeft(user_id=uid, product_id=pid, until=old, created_at=old))
    async with sm() as s, s.begin():
        await shop_service.skip(s, user_id=uid, product_id=pid, filtered=True)
    async with sm() as s:
        row = await s.scalar(select(ShopSwipeLeft).where(ShopSwipeLeft.user_id == uid))
    assert row is not None
    assert row.created_at > datetime.now(UTC) - timedelta(minutes=5)
    assert row.filtered is True
