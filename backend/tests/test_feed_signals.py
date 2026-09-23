"""Поведенческие сигналы ленты (docs/architecture/feed-signals.md, v1 + §12).

Покрытие по FR: транзакционность записи со свайпом (§4.3) · клэмпы (§4.1) · UNFAVORITE (§9 п.1)
· лесенка глубоких исходов включая сторно (§12.3) · rate-limit (§4.4) · ретеншн батчами
(§3.3/§12.1) · сырьё и агрегат — всем (D-127, договорное основание) · мастер-флаг OFF =
поля молча игнорируются (§6) · одна голова alembic.
"""

from __future__ import annotations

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
    other_season = (
        TasteSeason.WINTER if datetime.now(UTC).month not in (12, 1, 2) else TasteSeason.SUMMER
    )
    async with sm() as s, s.begin():
        s.add(
            UserCategoryTaste(
                user_id=uid,
                category_key="TOPS_SWEATERS",
                season=other_season,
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


async def test_coec_baseline_by_session_seq_buckets(
    sm: async_sessionmaker, signals_on: None
) -> None:
    uid = await _user(sm, "+79910000161", opt_in=True)
    # бакет 1–10: 2 favorite + 2 skip (rate 0.5); бакет 11–30: 1 favorite (rate 1.0); 31+: пусто
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=2, session_seq=3)
    await _raw(sm, uid, outcome=InteractionOutcome.SKIP, n=2, session_seq=9)
    await _raw(sm, uid, outcome=InteractionOutcome.FAVORITE, n=1, session_seq=15)
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s:
            out = await compute_coec_baseline(s, test_redis)
        assert out == {"coec_rows": 5}
        data = await test_redis.hgetall(COEC_BASELINE_KEY)
    finally:
        await test_redis.aclose()
    assert data["n:1_10"] == "4" and float(data["rate:1_10"]) == pytest.approx(0.5)
    assert data["n:11_30"] == "1" and float(data["rate:11_30"]) == pytest.approx(1.0)
    assert data["n:31_plus"] == "0" and data["rate:31_plus"] == ""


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

    assert out == {"taste_upserted": 0, "positions_nulled": 0, "interactions_purged": 0}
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
    from app.models.shop_out_intent import ShopOutIntent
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
        for _ in range(2):
            s.add(
                ShopOutIntent(
                    user_id=uid, product_id=pid, store_id=store_id, category_key="DRESSES_DRESSES"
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
    """Карточку сняли (`product_id` → NULL по SET NULL), а намерение своей категории и магазина
    не теряет — снимок на то и снимок. Без него чистка каталога стирала бы самый сильный сигнал."""
    from app.models.shop import ShopProduct
    from app.models.shop_out_intent import ShopOutIntent
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910000304", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    async with sm() as s, s.begin():
        s.add(
            ShopOutIntent(
                user_id=uid, product_id=pid, store_id=store_id, category_key="DRESSES_DRESSES"
            )
        )
    async with sm() as s, s.begin():
        await s.execute(ShopProduct.__table__.delete().where(ShopProduct.id == pid))
    async with sm() as s:
        intent = await s.scalar(select(ShopOutIntent).where(ShopOutIntent.user_id == uid))
    assert intent is not None and intent.product_id is None and intent.store_id == store_id

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        store_row = await s.scalar(select(UserStoreTaste).where(UserStoreTaste.user_id == uid))
    assert row is not None and row.taste_score == pytest.approx(4.0, abs=0.02)
    assert store_row is not None and store_row.store_id == store_id


async def test_store_taste_sums_by_store_and_drops_opted_out_and_deleted(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """`user_store_taste`: Σ по парам магазина (сердце +1, скип −0.5 → 0.5). Человек с
    выключателем и удалившийся выпадают из охвата лесенок МАГАЗИНОВ: строка сносится на первом же
    пересчёте, а из сердец и скипов профиль по категории заново не отрастает. Даром-лесенку
    выключатель не трогает (D-127): свайп вправо по вещи по-прежнему даёт вкус."""
    from app.models.shop import ShopFavorite, ShopSwipeLeft
    from app.models.user_store_taste import UserStoreTaste
    from app.services import shop_personalization

    alive = await _user(sm, "+79910000305", opt_in=True)
    opted = await _user(sm, "+79910000306", opt_in=True)
    gone = await _user(sm, "+79910000307", opt_in=True)
    giver = await _user(sm, "+79910000308")
    cid = await _category(sm)
    liked = await _shop_product(sm)
    skipped = await _shop_product(sm)
    store_id = await _store_of(sm, liked)
    item_id = await _item(sm, giver, cid)
    async with sm() as s, s.begin():
        for uid in (alive, opted, gone):
            s.add(ShopFavorite(user_id=uid, product_id=liked, saved_price=2990))
            s.add(
                ShopSwipeLeft(
                    user_id=uid, product_id=skipped, until=datetime.now(UTC) + timedelta(days=7)
                )
            )
        s.add(Favorite(user_id=opted, item_id=item_id))  # Даром-сигнал у человека с выключателем

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_taste = (await s.scalars(select(UserStoreTaste))).all()
    rows = {(r.user_id, r.store_id): r.taste_score for r in store_taste}
    assert set(rows) == {(alive, store_id), (opted, store_id), (gone, store_id)}
    assert all(v == pytest.approx(0.5, abs=0.02) for v in rows.values()), rows

    async with sm() as s, s.begin():
        u_opted = await s.get(User, opted)
        u_gone = await s.get(User, gone)
        assert u_opted is not None and u_gone is not None
        await shop_personalization.set_opt_out(s, u_opted, True)  # стирает накопленное
        u_gone.deleted_at = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_users = {r.user_id for r in (await s.scalars(select(UserStoreTaste))).all()}
        taste = {
            r.user_id: r.taste_score for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
    assert store_users == {alive}, "выключатель и удаление выводят из охвата лесенок магазинов"
    assert taste[alive] == pytest.approx(0.5, abs=0.02)
    assert gone not in taste
    # У человека с выключателем профиль по категории — ТОЛЬКО из Даром: +1 за favorite, без
    # +0.5 от сердца и скипа в магазине.
    assert taste[opted] == pytest.approx(1.0, abs=0.02), taste
