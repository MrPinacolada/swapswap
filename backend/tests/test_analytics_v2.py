"""D-183: аналитика v2 — события привязаны к человеку псевдонимом (security 12.10, волна 1).

Замки:
- человек (`actor_id`) — только с сервера; клиент не может ни прислать его, ни подделать;
- в строке с человеком нет `session_id`, `product_id`, `store_id`;
- партнёрская метка (`subid`) не совпадает ни с сессией, ни с запуском, ни с заходом строк
  человека; `shop_out` в `analytics_events` больше нет, клики — до часа и со случайным id;
- строка без человека не делит с его строками ни session, ни launch, ни episode;
- pre-auth связывание — только после входа по коду, в окне 30 минут, не больше 10 строк;
- ретеншн 180 / 365 дней и удаление аккаунта снимают привязку;
- форма props, закрытые схемы новых событий, суточные потолки;
- без ключей всё как раньше, и старт не падает;
- CRM не отдаёт ни `actor_id`, ни `episode_id`, ни `client_at`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import warnings
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging_setup import _log_analytics_keys
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import (
    ItemCondition,
    ItemStatus,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.item import Item
from app.models.look import Look
from app.models.shop import ShopOutClick, ShopProduct, ShopStore
from app.models.shop_interaction import ShopInteraction
from app.models.user import User
from app.services import account_service, analytics
from app.services.storage import MemoryStorageProvider
from app.workers.retention import purge_session_analytics

SM = async_sessionmaker[AsyncSession]

ACTOR_KEY = "test-actor-key-" + "a" * 32
SUBID_KEY = "test-subid-key-" + "b" * 32


@pytest.fixture
def keys_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", ACTOR_KEY)
    monkeypatch.setattr(s, "subid_key", SUBID_KEY)


@pytest.fixture
def keys_off(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "")
    monkeypatch.setattr(s, "subid_key", "")


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", **kw)
        s.add(u)
        await s.flush()
        return u.id


def _token(uid: int) -> str:
    return create_access_token(uid)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(uid)}"}


async def _rows(sm: SM, *where: Any) -> list[AnalyticsEvent]:
    async with sm() as s:
        return list(
            (
                await s.scalars(select(AnalyticsEvent).where(*where).order_by(AnalyticsEvent.id))
            ).all()
        )


async def _batch(
    api: httpx.AsyncClient,
    uid: int,
    launch: str,
    events: list[dict[str, Any]],
    *,
    token: str | None = None,
    **extra: Any,
) -> None:
    r = await api.post(
        "/analytics/batch",
        json={"launch_id": launch, "platform": "android", "events": events, **extra},
        headers={"Authorization": f"Bearer {token or _token(uid)}"},
    )
    assert r.status_code == 204, r.text


def _ev(n: int, type_: str = "client:feed_opened", **kw: Any) -> dict[str, Any]:
    return {"type": type_, "client_event_id": f"evt-v2-{n:06d}", **kw}


async def _assert_nothing_shared(sm: SM) -> None:
    """Тест-замок security 12.10: строка без человека не делит с его строками ни session, ни
    launch, ни episode — ни в открытом виде, ни голым sha256 запуска."""
    rows = await _rows(sm)
    mine = [r for r in rows if r.actor_id is not None or r.actor_kv is not None]
    others = [r for r in rows if r.actor_id is None and r.actor_kv is None]
    ids = {r.launch_id for r in mine} | {r.episode_id for r in mine}
    ids.discard(None)
    derived = {analytics.launch_hash(x) for x in ids if x}
    for r in mine:
        assert r.session_id is None, r.event_type
    for r in others:
        assert r.session_id not in ids | derived, (r.event_type, r.session_id)
        assert r.launch_id is None and r.episode_id is None, r.event_type
        props = r.props or {}
        assert props.get("launch_id") not in ids, (r.event_type, props)
        assert props.get("episode_id") not in ids, (r.event_type, props)


async def _seed_shop(sm: SM) -> tuple[int, int, int]:
    """Человек, выпущенный магазин и товар — (user_id, product_id, store_id)."""
    async with sm() as s, s.begin():
        u = User(phone="+79995583001", name="Аня")
        s.add(Category(key="DRESSES", name="Платья", base_price_points=9, group_key="DRESSES"))
        store = ShopStore(
            connector_key="admitad_v2",
            network=ShopNetwork.ADMITAD,
            external_id="183",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add_all([u, store])
        await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key="v2-1",
            title="Платье",
            category_key="DRESSES",
            price=2990,
            pictures=["https://cdn.example/v2.jpg"],
            out_url="https://ad.example/g/v2/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        s.add(p)
        await s.flush()
        return u.id, p.id, store.id


async def _item(sm: SM, owner_id: int) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_V2", name="Топы", base_price_points=9, group_key="TOPS")
        s.add(c)
        await s.flush()
        it = Item(
            owner_id=owner_id,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Топ",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


# ── Актор: только сервер, строка без сессии и без товара ────────────────────────────────────


async def test_actor_comes_only_from_the_server(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """`actor_id` — HMAC от user_id из JWT. Поле `actor_id` в событии и в батче игнорируется
    схемой, а в props роняет событие: подделка рядом с настоящей колонкой путала бы выгрузку."""
    uid = await _user(sm, "+79995583010")
    await _batch(
        api,
        uid,
        "launch-v2-act-01",
        [
            _ev(1, actor_id="f" * 24, episode_id="episode-act-01"),
            _ev(2, "client:undo", props={"actor_id": "f" * 24}),
            _ev(3, "client:undo", props={"episode_id": "episode-forged"}),
        ],
        actor_id="f" * 24,
        schema_version=2,
    )
    rows = await _rows(sm, AnalyticsEvent.event_type.like("client:%"))
    assert [r.event_type for r in rows] == ["client:feed_opened"]
    row = rows[0]
    assert row.actor_id == analytics.actor_id_for(uid) and row.actor_id != "f" * 24
    # Формула из спеки: первые 24 hex HMAC-SHA256(ANALYTICS_ACTOR_KEY, "actor:v1:" + user_id).
    assert (
        row.actor_id
        == hmac.new(ACTOR_KEY.encode(), f"actor:v1:{uid}".encode(), hashlib.sha256).hexdigest()[:24]
    )
    assert row.actor_kv == analytics.ACTOR_KV
    assert row.session_id is None
    assert (row.launch_id, row.episode_id, row.schema_version) == (
        "launch-v2-act-01",
        "episode-act-01",
        2,
    )
    assert "launch_id" not in (row.props or {})
    assert (row.props or {}).get("platform") == "android"


async def test_actor_row_drops_session_product_and_store(sm: SM, keys_on: None) -> None:
    """Серверный вызов с человеком: `session_id`, `product_id`, `store_id` в строку не попадают,
    даже если место вызова их передало. Без человека та же строка — как была."""
    async with sm() as s, s.begin():
        analytics.emit(
            s,
            "shop_favorite_add",
            session_id="a" * 16,
            props={"product_id": 1, "store_id": 2, "kind": "x"},
            actor=7,
        )
        analytics.emit(s, "shop_favorite_remove", props={"product_id": 1}, actor=7)
        analytics.emit(s, "shop_out_context", session_id="b" * 16, props={"product_id": 1})
    by_type = {r.event_type: r for r in await _rows(sm)}
    fav = by_type["shop_favorite_add"]
    assert fav.actor_id == analytics.actor_id_for(7)
    assert fav.session_id is None and fav.props == {"kind": "x"}
    assert by_type["shop_favorite_remove"].props is None
    ctx = by_type["shop_out_context"]
    assert ctx.actor_id is None and ctx.session_id == "b" * 16 and ctx.props == {"product_id": 1}


async def test_server_swipes_carry_the_actor(api: httpx.AsyncClient, sm: SM, keys_on: None) -> None:
    """Сердечко и смахивание Даром — серверные события с человеком; смахивание — новое (история
    «мимо» больше не зависит от 3-дневной таблицы `swipe_lefts`). Повтор — не второе событие."""
    owner = await _user(sm, "+79995583020")
    taker = await _user(sm, "+79995583021")
    left_item = await _item(sm, owner)
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=(await s.get(Item, left_item)).category_id,  # type: ignore[union-attr]
            photos=["items/y.jpg"],
            title="Юбка",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        right_item = it.id
    for _ in range(2):
        r = await api.post("/swipes/left", json={"item_id": left_item}, headers=_auth(taker))
        assert r.status_code == 204, r.text
    r = await api.post("/swipes/right", json={"item_id": right_item}, headers=_auth(taker))
    assert r.status_code == 204, r.text
    left = await _rows(sm, AnalyticsEvent.event_type == "swipe_left")
    right = await _rows(sm, AnalyticsEvent.event_type == "swipe_right")
    assert len(left) == 1 and len(right) == 1
    for row in (*left, *right):
        assert row.actor_id == analytics.actor_id_for(taker) and row.session_id is None
    assert left[0].item_id == left_item


# ── Партнёрская метка и уходы в магазин ─────────────────────────────────────────────────────


async def test_subid_is_its_own_pseudonym_and_shop_out_is_gone(
    api: httpx.AsyncClient, sm: SM, keys_on: None, shop_on: None
) -> None:
    """`subid` = HMAC(SUBID_KEY, "subid:" + токен)[:16]: не хэш сессии и не совпадает ни с
    запуском, ни с заходом, ни с сессией строк человека. Событие `shop_out` в поток не пишется;
    в журнале кликов время — середина часа, id — случайный."""
    uid, pid, _store = await _seed_shop(sm)
    token = _token(uid)
    headers = {"Authorization": f"Bearer {token}"}
    expected = analytics.subid(token)
    assert expected != analytics.session_hash(token) and len(expected) == 16

    for _ in range(2):
        r = await api.post(f"/shop/products/{pid}/out", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["url"].endswith(f"subid={expected}")
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-v2-sub-01",
            "schema_version": 2,
            "events": [_ev(10, "client:shop_view", episode_id="episode-sub-01")],
        },
        headers=headers,
    )
    assert r.status_code == 204, r.text
    assert (await api.get("/shop/feed", headers=headers)).status_code == 200

    rows = await _rows(sm)
    assert not [r for r in rows if r.event_type == "shop_out"]
    mine = [r for r in rows if r.actor_id is not None]
    assert {r.event_type for r in mine} >= {"client:shop_view", "shop_feed_loaded"}
    for row in mine:
        assert expected not in {row.session_id, row.launch_id, row.episode_id}
        assert expected not in (row.props or {}).values()
    await _assert_nothing_shared(sm)

    async with sm() as s:
        clicks = list(await s.scalars(select(ShopOutClick)))
    assert len(clicks) == 2 and {c.subid for c in clicks} == {expected}
    for c in clicks:
        assert (c.created_at.minute, c.created_at.second, c.created_at.microsecond) == (30, 0, 0)
        assert c.created_at <= datetime.now(UTC) + timedelta(minutes=31)
    a, b = sorted(c.id for c in clicks)
    assert b - a != 1 and b > 2**40, "id клика из последовательности — порядок снова читается"


async def test_without_keys_subid_and_rows_are_as_before(
    api: httpx.AsyncClient, sm: SM, keys_off: None
) -> None:
    """Без ключей — ровно прежнее поведение: метка = хэш сессии, строки батча с `session_id` и
    запуском в props, человека нет нигде, `client_at` не пишется."""
    uid = await _user(sm, "+79995583030")
    token = _token(uid)
    assert not analytics.actor_enabled()
    assert analytics.subid(token) == analytics.session_hash(token)
    await _batch(
        api,
        uid,
        "launch-v2-off-01",
        [_ev(20, at=datetime.now(UTC).isoformat(), episode_id="episode-off-01")],
        token=token,
        schema_version=2,
    )
    rows = await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")
    assert len(rows) == 1
    row = rows[0]
    assert row.session_id == analytics.session_hash(token)
    assert (row.props or {}).get("launch_id") == "launch-v2-off-01"
    assert row.actor_id is None and row.actor_kv is None
    assert row.launch_id is None and row.episode_id is None and row.client_at is None
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=uid)
    swipe = (await _rows(sm, AnalyticsEvent.event_type == "swipe_right"))[0]
    assert swipe.actor_id is None


# ── Форма props, закрытые схемы, старый клиент ──────────────────────────────────────────────


async def test_actor_props_must_be_flat_short_scalars(
    api: httpx.AsyncClient, sm: SM, keys_on: None, caplog: pytest.LogCaptureFixture
) -> None:
    uid = await _user(sm, "+79995583040")
    bad = [
        {"nested": {"a": 1}},
        {"list": [1, 2]},
        {"long": "x" * 65},
        {"big": 10_000_001},
        {f"k{i}": i for i in range(13)},
    ]
    good = [
        {"s": "x" * 64, "n": -10_000_000, "f": 1.5, "b": True, "none": None},
        {f"k{i}": i for i in range(12)},
    ]
    events = [_ev(100 + i, "client:undo", props=p) for i, p in enumerate(bad)]
    events += [_ev(200 + i, "client:feed_opened", props=p) for i, p in enumerate(good)]
    with caplog.at_level(logging.WARNING, logger="swap.client"):
        await _batch(api, uid, "launch-v2-shape-1", events)
    assert await _rows(sm, AnalyticsEvent.event_type == "client:undo") == []
    assert len(await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")) == 2
    drops = [r.getMessage() for r in caplog.records if "drop client:undo" in r.getMessage()]
    assert len(drops) == len(bad), drops
    actor = analytics.actor_id_for(uid)
    assert actor and actor not in caplog.text  # псевдоним в логи не уходит


@pytest.mark.parametrize("mode", ["keys_on", "keys_off"])
async def test_new_events_have_closed_schemas(
    api: httpx.AsyncClient, sm: SM, mode: str, request: pytest.FixtureRequest
) -> None:
    """`feed_switch` (с `via = cta` из контракта мобилки 12.10), `deck_end`, `episode_start`,
    `ota_update`: лишний или пропущенный ключ, значение вне перечисления — дроп; при любом
    режиме привязки."""
    request.getfixturevalue(mode)
    uid = await _user(sm, "+79995583050")
    ok: list[tuple[str, dict[str, Any]]] = [
        ("client:feed_switch", {"from": "shop", "to": "free", "via": "header"}),
        ("client:feed_switch", {"from": "shop", "to": "free", "via": "cta"}),
        ("client:feed_switch", {"from": "kids", "to": "shop", "via": "chip"}),
        ("client:deck_end", {"feed": "kids"}),
        ("client:episode_start", {"cold": True}),
        ("client:ota_update", {"stage": "timeout", "cold": False, "ms": 8000}),
        ("client:ota_update", {"stage": "cancelled", "cold": True, "ms": 0}),
    ]
    bad: list[tuple[str, dict[str, Any]]] = [
        ("client:feed_switch", {"from": "shop", "to": "free", "via": "swipe"}),
        ("client:feed_switch", {"from": "shop", "to": "darom", "via": "header"}),
        ("client:feed_switch", {"from": "shop", "to": "free"}),
        ("client:feed_switch", {"from": "shop", "to": "free", "via": "chip", "x": 1}),
        ("client:deck_end", {"feed": "all"}),
        ("client:deck_end", {}),
        ("client:episode_start", {"cold": "yes"}),
        ("client:ota_update", {"stage": "crashed", "cold": True, "ms": 1}),
        ("client:ota_update", {"stage": "shown", "cold": True, "ms": -1}),
        ("client:ota_update", {"stage": "shown", "cold": True, "ms": True}),
        ("client:ota_update", {"stage": "shown", "cold": 1, "ms": 5}),
    ]
    events = [
        _ev(300 + i, t, props=p, episode_id="episode-sch-001") for i, (t, p) in enumerate(ok + bad)
    ]
    await _batch(api, uid, f"launch-v2-{mode}", events, schema_version=2)
    got = sorted(
        (r.event_type, tuple(sorted((r.props or {}).items())))
        for r in await _rows(sm, AnalyticsEvent.event_type.like("client:%"))
    )
    want = sorted(
        (t, tuple(sorted({**p, "platform": "android"}.items())))
        if mode == "keys_on"
        else (
            t,
            tuple(sorted({**p, "platform": "android", "launch_id": f"launch-v2-{mode}"}.items())),
        )
        for t, p in ok
    )
    assert got == want


@pytest.mark.parametrize("mode", ["keys_on", "keys_off"])
async def test_old_batch_without_episode_or_schema_is_accepted(
    api: httpx.AsyncClient, sm: SM, mode: str, request: pytest.FixtureRequest
) -> None:
    """Старый бандл (и досылка сохранённого `session_end`) шлёт батч без `episode_id` и
    `schema_version` — принимается в обоих режимах, без дропов."""
    request.getfixturevalue(mode)
    uid = await _user(sm, "+79995583060")
    await _batch(
        api,
        uid,
        "launch-v2-old-001",
        [
            _ev(
                400,
                "client:session_end",
                props={
                    "swipes_take": 3,
                    "swipes_skip": 7,
                    "feed_mode": "all",
                    "screens_visited_count": 4,
                    "duration_sec": 61,
                    "media_retry": 0,
                    "media_fail": 0,
                },
            ),
            _ev(401, "client:tap", props={"target": "upload_start"}),
            _ev(402, "client:screen_view", props={"screen": "Feed"}),
        ],
    )
    rows = await _rows(sm, AnalyticsEvent.event_type.like("client:%"))
    assert len(rows) == 3
    for r in rows:
        assert r.episode_id is None and r.schema_version is None
        if mode == "keys_on":
            assert r.actor_id is not None and r.launch_id == "launch-v2-old-001"
        else:
            assert r.actor_id is None and (r.props or {}).get("launch_id") == "launch-v2-old-001"


async def test_bad_episode_or_launch_format_is_rejected(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    uid = await _user(sm, "+79995583070")
    for body in (
        {"launch_id": "launch v2 bad", "events": [_ev(500)]},
        {"launch_id": "short", "events": [_ev(501)]},
        {"launch_id": "launch-v2-ok-0001", "events": [_ev(502, episode_id="ep;drop")]},
        {"launch_id": "launch-v2-ok-0001", "schema_version": 10, "events": [_ev(503)]},
    ):
        r = await api.post("/analytics/batch", json=body, headers=_auth(uid))
        assert r.status_code == 422, body
    assert await _rows(sm) == []


async def test_client_at_is_kept_only_inside_the_window(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Время устройства — в `client_at` строки с человеком, только в окне [now − 48 ч,
    now + 5 мин]; вне окна, без зоны и мусор — NULL, событие при этом не теряется."""
    uid = await _user(sm, "+79995583080")
    now = datetime.now(UTC)
    cases = {
        "evt-at-000001": (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z"),
        "evt-at-000002": (now - timedelta(hours=47)).isoformat(),
        "evt-at-000003": (now - timedelta(hours=49)).isoformat(),
        "evt-at-000004": (now + timedelta(minutes=30)).isoformat(),
        "evt-at-000005": "вчера вечером",
        "evt-at-000006": now.replace(tzinfo=None).isoformat(),
    }
    events = [
        {"type": "client:undo", "client_event_id": cid, "at": at, "episode_id": "episode-at-01"}
        for cid, at in cases.items()
    ]
    await _batch(api, uid, "launch-v2-at-0001", events, schema_version=2)
    rows = await _rows(sm, AnalyticsEvent.event_type == "client:undo")
    assert len(rows) == len(cases)
    kept = sorted(r.client_at for r in rows if r.client_at is not None)
    assert len(kept) == 2
    assert abs((kept[1] - (now - timedelta(minutes=3))).total_seconds()) < 1
    assert abs((kept[0] - (now - timedelta(hours=47))).total_seconds()) < 1


def test_parse_client_at_window() -> None:
    now = datetime(2026, 10, 12, 12, 0, tzinfo=UTC)
    assert analytics.parse_client_at("2026-10-12T11:59:00Z", now=now) is not None
    assert analytics.parse_client_at("2026-10-12T12:04:59+00:00", now=now) is not None
    assert analytics.parse_client_at("2026-10-12T12:05:01+00:00", now=now) is None
    assert analytics.parse_client_at("2026-10-10T11:59:00+00:00", now=now) is None
    assert analytics.parse_client_at("2026-10-12T15:00:00+03:00", now=now) == now
    assert analytics.parse_client_at(None, now=now) is None


# ── Суточные потолки ─────────────────────────────────────────────────────────────────────────


async def test_daily_caps_per_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_episodes_per_day", 2)
    monkeypatch.setattr(s, "analytics_actor_events_per_day", 6)
    uid = await _user(sm, "+79995583090")
    events = [_ev(600 + i, episode_id=f"episode-cap-{i % 3:03d}") for i in range(6)]
    await _batch(api, uid, "launch-v2-cap-0001", events, schema_version=2)
    rows = await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")
    # Третий заход дня не влез: его события дропнуты, первые два — целиком.
    assert sorted({str(r.episode_id) for r in rows}) == ["episode-cap-000", "episode-cap-001"]
    assert len(rows) == 4
    # Событийный бюджет (6) уже израсходован резервом первого батча — дальше дроп.
    await _batch(api, uid, "launch-v2-cap-0001", [_ev(700, episode_id="episode-cap-000")])
    assert len(await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")) == 4


# ── Pre-auth связывание ─────────────────────────────────────────────────────────────────────


async def _public(api: httpx.AsyncClient, launch: str, screens: list[str], n0: int) -> None:
    events: list[dict[str, Any]] = [{"type": "client:app_open", "client_event_id": f"pub-{n0:08d}"}]
    events += [
        {
            "type": "client:screen_view",
            "client_event_id": f"pub-{n0 + i + 1:08d}",
            "props": {"screen": sc},
        }
        for i, sc in enumerate(screens)
    ]
    r = await api.post(
        "/analytics/public-batch",
        json={"launch_id": launch, "platform": "ios", "events": events},
    )
    assert r.status_code == 204, r.text


async def test_preauth_rows_link_after_code_login(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    launch = "launch-v2-pre-001"
    await _public(api, launch, ["Splash", "Phone", "Code"], 1000)
    pre = await _rows(sm, AnalyticsEvent.event_type.in_(("client:app_open", "client:screen_view")))
    assert len(pre) == 4
    # До входа: без человека, сессия — HMAC запуска (не голый sha256), запуска в props нет.
    for r in pre:
        assert r.actor_id is None and r.session_id == analytics.preauth_session_id(launch)
        assert r.session_id != analytics.launch_hash(launch)
        assert "launch_id" not in (r.props or {})

    uid = await _user(sm, "+79995583100")
    await _batch(api, uid, launch, [_ev(800, episode_id="episode-pre-01")], schema_version=2)
    linked = await _rows(
        sm, AnalyticsEvent.event_type.in_(("client:app_open", "client:screen_view"))
    )
    assert len(linked) == 4
    for r in linked:
        assert r.actor_id == analytics.actor_id_for(uid) and r.actor_kv == analytics.ACTOR_KV
        assert r.session_id is None and r.launch_id == launch
    # Второй авторизованный батч того же запуска ничего больше не связывает (идемпотентно).
    await _public(api, launch, ["Code"], 1100)
    await _batch(api, uid, launch, [_ev(801, episode_id="episode-pre-01")], schema_version=2)
    late = await _rows(sm, AnalyticsEvent.actor_id.is_(None))
    assert [r.event_type for r in late] == ["client:app_open", "client:screen_view"]
    await _assert_nothing_shared(sm)


async def test_preauth_rows_stay_unlinked_without_code_screen(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Экрана кода в этом запуске не было — это мог быть другой человек: не связываем, и с
    его строками непривязанные pre-auth строки ничего не делят."""
    launch = "launch-v2-pre-002"
    await _public(api, launch, ["Splash", "Phone"], 2000)
    uid = await _user(sm, "+79995583110")
    await _batch(api, uid, launch, [_ev(810, episode_id="episode-pre-02")], schema_version=2)
    pre = await _rows(sm, AnalyticsEvent.event_type.in_(("client:app_open", "client:screen_view")))
    assert len(pre) == 3 and all(r.actor_id is None for r in pre)
    await _assert_nothing_shared(sm)


async def test_preauth_link_window_is_30_minutes_and_10_rows(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    launch = "launch-v2-pre-003"
    sid = analytics.preauth_session_id(launch)
    async with sm() as s, s.begin():
        # Старая строка с экраном кода — вне окна: она не связывается и связывание не включает.
        analytics.emit(s, "client:screen_view", session_id=sid, props={"screen": "Code"})
    async with sm() as s, s.begin():
        await s.execute(
            update(AnalyticsEvent).values(created_at=datetime.now(UTC) - timedelta(minutes=31))
        )
    uid = await _user(sm, "+79995583120")
    await _batch(api, uid, launch, [_ev(820)], schema_version=2)
    assert all(r.actor_id is None for r in await _rows(sm, AnalyticsEvent.session_id == sid))

    launch = "launch-v2-pre-004"
    sid = analytics.preauth_session_id(launch)
    async with sm() as s, s.begin():
        analytics.emit(s, "client:screen_view", session_id=sid, props={"screen": "Code"})
        for _ in range(11):
            analytics.emit(s, "client:screen_view", session_id=sid, props={"screen": "Phone"})
    async with sm() as s, s.begin():
        first = (
            await s.scalars(
                select(AnalyticsEvent.id)
                .where(AnalyticsEvent.session_id == sid)
                .order_by(AnalyticsEvent.id)
            )
        ).first()
        # Экран кода — самый свежий: в выборку 10 последних он попадает.
        await s.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.id == first)
            .values(created_at=datetime.now(UTC) + timedelta(seconds=1))
        )
    await _batch(api, uid, launch, [_ev(821)], schema_version=2)
    rows = await _rows(
        sm, AnalyticsEvent.launch_id == launch, AnalyticsEvent.event_type == "client:screen_view"
    )
    assert len(rows) == 10
    assert len(await _rows(sm, AnalyticsEvent.session_id == sid)) == 2


# ── Ретеншн и удаление аккаунта ─────────────────────────────────────────────────────────────


async def test_retention_detaches_at_180_and_deletes_at_365(sm: SM, keys_on: None) -> None:
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=1, episode_id="episode-ret-1")
        analytics.emit(s, "swipe_right", item_id=2, actor=1, episode_id="episode-ret-2")
        analytics.emit(s, "swipe_right", item_id=3, actor=1, episode_id="episode-ret-3")
        analytics.emit(s, "client:undo", session_id="c" * 16)
        analytics.emit(s, "item_uploaded", item_id=4)
    ages = {1: 400, 2: 200, 3: 10, None: 400}
    async with sm() as s, s.begin():
        for item_id, days in ages.items():
            cond = (
                AnalyticsEvent.item_id == item_id
                if item_id
                else AnalyticsEvent.event_type == "client:undo"
            )
            await s.execute(
                update(AnalyticsEvent)
                .where(cond)
                .values(created_at=datetime.now(UTC) - timedelta(days=days))
            )
        await s.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.item_id == 4)
            .values(created_at=datetime.now(UTC) - timedelta(days=400))
        )
    await purge_session_analytics(sm, days=365, actor_days=180)
    left = {r.item_id: r for r in await _rows(sm)}
    assert set(left) == {2, 3, 4}  # 400-дневные с человеком и с сессией удалены, агрегат жив
    assert (left[2].actor_id, left[2].actor_kv, left[2].episode_id) == (
        None,
        analytics.ACTOR_KV_DETACHED,
        None,
    )
    assert left[3].actor_id is not None and left[3].episode_id == "episode-ret-3"
    # Строка, с которой привязку сняли, не становится вечной: через год её всё равно удалят.
    async with sm() as s, s.begin():
        await s.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.item_id == 2)
            .values(created_at=datetime.now(UTC) - timedelta(days=366))
        )
    await purge_session_analytics(sm, days=365, actor_days=180)
    assert {r.item_id for r in await _rows(sm)} == {3, 4}


async def test_account_deletion_unbinds_the_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    uid = await _user(sm, "+79995583130")
    other = await _user(sm, "+79995583131")
    await _batch(api, uid, "launch-v2-del-001", [_ev(900, episode_id="episode-del-01")])
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=uid)
        analytics.emit(s, "swipe_right", item_id=2, actor=other)
    await account_service.delete_account(sm, user_id=uid, storage=MemoryStorageProvider())
    rows = await _rows(sm)
    gone = analytics.actor_id_for(uid)
    assert all(r.actor_id != gone for r in rows)
    unbound = [r for r in rows if r.actor_kv == analytics.ACTOR_KV_DETACHED]
    assert len(unbound) == 2
    assert all(r.actor_id is None and r.episode_id is None for r in unbound)
    assert [r.actor_id for r in rows if r.item_id == 2] == [analytics.actor_id_for(other)]


# ── Ключи и старт ────────────────────────────────────────────────────────────────────────────


def _prod(**over: object) -> dict[str, object]:
    """Минимальный набор, с которым прод-гарды пропускают старт (как в test_moodboard)."""
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "item_geo_secret": "y" * 40,
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
        "admin_password": "a-very-long-admin-password",
    }
    base.update(over)
    return base


def _prod_settings(**over: object) -> Settings:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Settings(_env_file=None, **_prod(**over))  # type: ignore[arg-type]


def test_prod_key_guard_rejects_without_crashing() -> None:
    """Негодный ключ в проде — громкая ошибка и «ключа нет», но НЕ падение старта."""
    ok = _prod_settings(analytics_actor_key=ACTOR_KEY, subid_key=SUBID_KEY)
    assert ok.analytics_actor_enabled and ok.analytics_key_problems == ()

    short = _prod_settings(analytics_actor_key="short", subid_key=SUBID_KEY)
    assert short.analytics_actor_key == "" and short.subid_key == SUBID_KEY
    assert not short.analytics_actor_enabled
    assert any("ANALYTICS_ACTOR_KEY" in p for p in short.analytics_key_problems)

    jwt = _prod_settings(analytics_actor_key="x" * 40, subid_key=SUBID_KEY)
    assert jwt.analytics_actor_key == "" and not jwt.analytics_actor_enabled

    other = _prod_settings(analytics_actor_key=ACTOR_KEY, subid_key="y" * 40)
    assert other.subid_key == "" and other.analytics_actor_key == ACTOR_KEY

    same = _prod_settings(analytics_actor_key=ACTOR_KEY, subid_key=ACTOR_KEY)
    assert same.analytics_actor_key == "" and same.subid_key == ""
    assert len(same.analytics_key_problems) == 2
    # Значения ключей не печатаются нигде — только имена переменных.
    assert all(ACTOR_KEY not in p for p in same.analytics_key_problems)

    none = _prod_settings()
    assert not none.analytics_actor_enabled and none.analytics_key_problems == ()


def test_dev_keys_are_not_checked() -> None:
    s = Settings(_env_file=None, analytics_actor_key="short", subid_key="short")
    assert s.analytics_actor_enabled and s.analytics_key_problems == ()


def test_startup_line_prints_fingerprints_not_keys(
    keys_on: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="swap.startup"):
        _log_analytics_keys()
    line = next(r.getMessage() for r in caplog.records if "analytics:" in r.getMessage())
    assert "actor_enabled=on" in line
    assert hashlib.sha256(ACTOR_KEY.encode()).hexdigest()[:8] in line
    assert hashlib.sha256(SUBID_KEY.encode()).hexdigest()[:8] in line
    assert ACTOR_KEY not in caplog.text and SUBID_KEY not in caplog.text


def test_startup_line_without_keys(keys_off: None, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="swap.startup"):
        _log_analytics_keys()
    assert "actor_enabled=off actor_key=- actor_kv=1 subid_key=-" in caplog.text


# ── CRM ──────────────────────────────────────────────────────────────────────────────────────


async def test_crm_events_never_show_the_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    uid = await _user(sm, "+79995583140")
    mod = await _user(sm, "+79995583141", is_moderator=True)
    await _batch(
        api,
        uid,
        "launch-v2-crm-001",
        [_ev(950, at=datetime.now(UTC).isoformat(), episode_id="episode-crm-01")],
        schema_version=2,
    )
    r = await api.get("/admin/analytics/events", headers=_auth(mod))
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert set(body[0]) == {
        "id",
        "created_at",
        "event_type",
        "session_id",
        "item_id",
        "deal_id",
        "props",
    }
    actor = analytics.actor_id_for(uid)
    assert actor and actor not in r.text and "episode-crm-01" not in r.text


async def test_crm_activity_counts_shop_and_ignores_daily_looks(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """DAU видит человека, который жил только в ленте Shop, и не видит того, у кого был лишь
    автоподбор образа дня; «образов собрано» — только свои; смахивания за 7 дней — по событию."""
    shopper = await _user(sm, "+79995583150")
    daily = await _user(sm, "+79995583151")
    mod = await _user(sm, "+79995583152", is_moderator=True)
    async with sm() as s, s.begin():
        s.add(ShopInteraction(user_id=shopper, outcome=ShopInteractionOutcome.HEART, lane="ADULT"))
        s.add(Look(user_id=daily, title="Образ дня", daily_on=date.today()))
        s.add(Look(user_id=shopper, title="Свой"))
        analytics.emit(s, "swipe_left", item_id=777)
        analytics.emit(s, "swipe_left", item_id=778)
    summary = (await api.get("/admin/analytics/summary", headers=_auth(mod))).json()
    assert summary["dau_today"] == 1
    assert summary["swipes_7d_skip"] == 2
    audience = (await api.get("/admin/analytics/audience", headers=_auth(mod))).json()
    assert (audience["looks_total"], audience["look_users"]) == (1, 1)


async def test_crm_entry_funnel_keeps_linked_launches(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Связанные pre-auth строки теряют `session_id`, но воронка входа считает их по запуску —
    иначе в ней остались бы одни отвалившиеся."""
    await _public(api, "launch-v2-fun-001", ["Splash", "Phone", "Code"], 3000)
    await _public(api, "launch-v2-fun-002", ["Splash", "Phone"], 3100)
    uid = await _user(sm, "+79995583160")
    mod = await _user(sm, "+79995583161", is_moderator=True)
    await _batch(api, uid, "launch-v2-fun-001", [_ev(960)], schema_version=2)
    funnels = (await api.get("/admin/analytics/funnels", headers=_auth(mod))).json()
    stages = {st["key"]: st["count"] for st in funnels["app_entry"]}
    assert stages == {"app_open": 2, "screen_phone": 2, "screen_code": 1}


# ── Справочник серверных событий с человеком сверяется с кодом ─────────────────────────────


def _emits_with_actor() -> set[str]:
    """Имена событий из вызовов `analytics.emit(..., actor=...)` в app/. По AST, а не грепом:
    вызов занимает несколько строк, имя бывает тернарником."""
    import ast
    from pathlib import Path

    def names(node: ast.expr) -> set[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.IfExp):
            return names(node.body) | names(node.orelse)
        return set()

    found: set[str] = set()
    root = Path(__file__).resolve().parents[1] / "app"
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "emit"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "analytics"
                and len(node.args) >= 2
                and any(k.arg == "actor" for k in node.keywords)
            ):
                found |= names(node.args[1])
    return found


def test_server_actor_events_match_the_code() -> None:
    with_actor = _emits_with_actor()
    missing = analytics.SERVER_ACTOR_EVENTS - with_actor
    assert not missing, f"в справочнике, но в коде без человека: {sorted(missing)}"
    extra = with_actor - analytics.SERVER_ACTOR_EVENTS
    assert not extra, f"в коде с человеком, но не в справочнике: {sorted(extra)}"
    # Чему человек запрещён решением D-183: вход, атрибуция, агрегат уходов, пуши, бот, согласия.
    banned = ("sms_", "tg_", "bot_", "push_send", "shop_out", "acquisition", "account_")
    leaked = sorted(n for n in with_actor if n.startswith(banned) or "consent" in n)
    assert not leaked, f"событие с человеком из запрещённого класса: {leaked}"
