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

Волна 2:
- новые события (`product_open`, `tryon_photo_picked`, `look_tryon_result_viewed`, `chat_open`,
  таргет `kids_chip`, свайпы по лентам в `session_end`) — закрытые схемы;
- схема есть у КАЖДОГО клиентского типа; реальные props мобилки проходят её без потерь;
  незнакомый ключ в строке человека вырезается (счёт в drop-логе), неверный тип или значение вне
  перечисления — дроп; старый `shop_card_tap` принимается;
- выборка pre-auth строк — только при отметке публичного канала об экране Code;
- платёжные события несут человека; `core_users_dump.py` с ключом заполняет поля по человеку.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import logging
import sys
import warnings
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import analytics as analytics_api
from app.core.config import Settings, get_settings
from app.core.logging_setup import _log_analytics_keys
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import (
    CreditWallet,
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TryonCreditType,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.look import Look
from app.models.shop import ShopOutClick, ShopProduct, ShopStore
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import account_service, activity, analytics
from app.services.quota_hits import msk_today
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


async def _assert_nothing_shared(
    sm: SM, *, launches: tuple[str, ...] = (), preauth_shared: tuple[str, ...] = ()
) -> None:
    """Тест-замок security 12.10: строка без человека не делит с его строками ни session, ни
    launch, ни episode — ни в колонках, ни в props, ни голым sha256.

    `launches` — открытые запуски теста: в строке человека их нет ни в каком виде (H-1, в колонке
    только `launch_ref`). `preauth_shared` — запуски, чьи НЕсвязанные pre-auth строки делят с его
    строками ссылку на запуск намеренно (tester 12.10, №8: один запуск — один ключ в воронке
    входа); только они и только `session_id = launch_ref` своего запуска."""
    rows = await _rows(sm)
    mine = [r for r in rows if r.actor_id is not None or r.actor_kv is not None]
    others = [r for r in rows if r.actor_id is None and r.actor_kv is None]
    ids = {r.launch_id for r in mine} | {r.episode_id for r in mine}
    ids.discard(None)
    derived = {analytics.launch_hash(x) for x in ids if x}
    allowed = {analytics.launch_ref(x) for x in preauth_shared}
    for r in mine:
        assert r.session_id is None, r.event_type
        for raw in launches:
            assert raw not in (r.launch_id, r.episode_id), (r.event_type, raw)
            assert analytics.launch_hash(raw) != r.launch_id, r.event_type
            assert raw not in (r.props or {}).values(), (r.event_type, r.props)
    for r in others:
        preauth_ok = (
            r.event_type in analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST and r.session_id in allowed
        )
        if not preauth_ok:
            assert r.session_id not in ids | derived, (r.event_type, r.session_id)
        assert r.launch_id is None and r.episode_id is None, r.event_type
        values = {v for v in (r.props or {}).values() if isinstance(v, str)}
        assert not values & ids, (r.event_type, r.props)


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
    # Запуск — ссылкой (H-1): первые 16 hex HMAC-SHA256(ключ, "launch:v1:" + launch_id).
    ref = hmac.new(ACTOR_KEY.encode(), b"launch:v1:launch-v2-act-01", hashlib.sha256).hexdigest()
    assert analytics.launch_ref("launch-v2-act-01") == ref[:16]
    assert (row.launch_id, row.episode_id, row.schema_version) == (ref[:16], "episode-act-01", 2)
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
    letters = "abcdefghijklm"
    bad = [
        {"nested": {"a": 1}},
        {"list": [1, 2]},
        {"long": "x" * 65},
        {"big": 10_000_001},
        {f"k_{letters[i]}": i for i in range(13)},
        # M-1: имя ключа — только `[a-z_]{1,40}`: в самом имени уезжали бы данные.
        {"k1": 1},
        {"Upper": 1},
        {"ключ": 1},
        {"a-b": 1},
        {"a b": 1},
        {"x" * 41: 1},
        {"": 1},
    ]
    good = [
        {"s": "x" * 64, "n": -10_000_000, "f": 1.5, "b": True, "none": None},
        {f"k_{letters[i]}": i for i in range(12)},
        {"x" * 40: 1, "_": 2, "items_bucket": "3-5"},
    ]
    events = [_ev(100 + i, "client:undo", props=p) for i, p in enumerate(bad)]
    events += [_ev(200 + i, "client:feed_opened", props=p) for i, p in enumerate(good)]
    with caplog.at_level(logging.WARNING, logger="swap.client"):
        await _batch(api, uid, "launch-v2-shape-1", events)
    assert await _rows(sm, AnalyticsEvent.event_type == "client:undo") == []
    assert len(await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")) == len(good)
    drops = [r.getMessage() for r in caplog.records if "drop client:undo" in r.getMessage()]
    assert len(drops) == len(bad), drops
    assert sum("props_bad_key" in d for d in drops) == 7, drops
    actor = analytics.actor_id_for(uid)
    assert actor and actor not in caplog.text  # псевдоним в логи не уходит


@pytest.mark.parametrize("mode", ["keys_on", "keys_off"])
async def test_new_events_have_closed_schemas(
    api: httpx.AsyncClient, sm: SM, mode: str, request: pytest.FixtureRequest
) -> None:
    """Типы, заведённые с D-183 (`feed_switch` с `via = cta`, `deck_end`, `episode_start`,
    `ota_update` и волна 2: `product_open`, `tryon_photo_picked`, `look_tryon_result_viewed`,
    `chat_open`): пропущенный ключ или значение вне перечисления — дроп, лишний ключ вырезается
    (волна 2: событие с новым полем не теряется); при любом режиме привязки."""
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
        *(("client:product_open", {"source": s}) for s in sorted(analytics.PRODUCT_OPEN_SOURCES)),
        ("client:tryon_photo_picked", {"source": "camera", "subject": "item"}),
        ("client:tryon_photo_picked", {"source": "saved", "subject": "look"}),
        ("client:look_tryon_result_viewed", {"partial": True}),
        ("client:chat_open", {"role": "giver"}),
        ("client:chat_open", {"role": "receiver"}),
    ]
    # Лишний ключ вырезается, событие остаётся.
    extra: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
        (
            "client:feed_switch",
            {"from": "shop", "to": "free", "via": "chip", "x": 1},
            {"from": "shop", "to": "free", "via": "chip"},
        ),
        ("client:product_open", {"source": "push", "rank": 3}, {"source": "push"}),
    ]
    bad: list[tuple[str, dict[str, Any]]] = [
        ("client:feed_switch", {"from": "shop", "to": "free", "via": "swipe"}),
        ("client:feed_switch", {"from": "shop", "to": "darom", "via": "header"}),
        ("client:feed_switch", {"from": "shop", "to": "free"}),
        ("client:deck_end", {"feed": "all"}),
        ("client:deck_end", {}),
        ("client:episode_start", {"cold": "yes"}),
        ("client:ota_update", {"stage": "crashed", "cold": True, "ms": 1}),
        ("client:ota_update", {"stage": "shown", "cold": True, "ms": -1}),
        ("client:ota_update", {"stage": "shown", "cold": True, "ms": True}),
        ("client:ota_update", {"stage": "shown", "cold": 1, "ms": 5}),
        ("client:product_open", {"source": "grid"}),  # `grid` — только у старого shop_card_tap
        ("client:product_open", {"source": "Платье в горошек"}),
        ("client:product_open", {}),
        ("client:tryon_photo_picked", {"source": "camera"}),
        ("client:tryon_photo_picked", {"source": "files", "subject": "item"}),
        ("client:look_tryon_result_viewed", {"partial": "no"}),
        ("client:chat_open", {"role": "admin"}),
        ("client:chat_open", {"role": None}),
    ]
    events = [
        _ev(300 + i, t, props=p, episode_id="episode-sch-001")
        for i, (t, p) in enumerate([*ok, *((t, p) for t, p, _ in extra), *bad])
    ]
    await _batch(api, uid, f"launch-v2-{mode}", events, schema_version=2)
    got = sorted(
        (r.event_type, tuple(sorted((r.props or {}).items())))
        for r in await _rows(sm, AnalyticsEvent.event_type.like("client:%"))
    )
    server = {"platform": "android"}
    if mode == "keys_off":
        server["launch_id"] = f"launch-v2-{mode}"
    want = sorted(
        (t, tuple(sorted({**p, **server}.items())))
        for t, p in [*ok, *((t, kept) for t, _, kept in extra)]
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
            assert r.actor_id is not None
            assert r.launch_id == analytics.launch_ref("launch-v2-old-001")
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
    # До входа: без человека, сессия — ссылка на запуск (HMAC, не голый sha256), запуска в props
    # нет.
    ref = analytics.launch_ref(launch)
    for r in pre:
        assert r.actor_id is None and r.session_id == analytics.preauth_session_id(launch) == ref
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
        assert r.session_id is None and r.launch_id == ref
    # После успешной привязки запуск больше не связывается (один раз на запуск).
    await _public(api, launch, ["Code"], 1100)
    await _batch(api, uid, launch, [_ev(801, episode_id="episode-pre-01")], schema_version=2)
    late = await _rows(sm, AnalyticsEvent.actor_id.is_(None))
    assert [r.event_type for r in late] == ["client:app_open", "client:screen_view"]
    # Запоздавшие несвязанные строки делят с его строками только ссылку на запуск — намеренно
    # (tester №8), и больше ничего.
    assert {r.session_id for r in late} == {ref}
    await _assert_nothing_shared(sm, launches=(launch,), preauth_shared=(launch,))


async def test_preauth_rows_stay_unlinked_without_code_screen(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Экрана кода в этом запуске не было — это мог быть другой человек: не связываем. С его
    строками непривязанные pre-auth строки делят только ссылку на запуск (`launch_ref`, один
    ключ запуска в воронке входа — tester 12.10 №8): ни человека, ни токена, ни открытого
    запуска."""
    launch = "launch-v2-pre-002"
    await _public(api, launch, ["Splash", "Phone"], 2000)
    uid = await _user(sm, "+79995583110")
    await _batch(api, uid, launch, [_ev(810, episode_id="episode-pre-02")], schema_version=2)
    pre = await _rows(sm, AnalyticsEvent.event_type.in_(("client:app_open", "client:screen_view")))
    assert len(pre) == 3 and all(r.actor_id is None for r in pre)
    await _assert_nothing_shared(sm, launches=(launch,), preauth_shared=(launch,))


@pytest.mark.parametrize("code_screen", [False, True])
async def test_keys_switched_on_mid_launch_share_nothing(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch, code_screen: bool
) -> None:
    """Security 12.10 H-1 / tester №4: без ключей запуск лежит открытым в props рядом с
    `session_id` = sha256(токена) = прежний `subid`. Ключи включили посреди ТОГО ЖЕ запуска —
    строки человека не делят ни с одной строкой без человека ни `session_id`, ни `launch_id`, ни
    значений props: в колонке у них только ссылка на запуск, посчитать которую без ключа нельзя.
    С экраном кода старые pre-auth строки связываются и сами становятся строками человека."""
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "")
    monkeypatch.setattr(s, "subid_key", "")
    launch = "launch-v2-switch-1"
    uid = await _user(sm, "+79995583170")
    token = _token(uid)
    old_subid = analytics.subid(token)
    assert old_subid == analytics.session_hash(token)
    await _public(api, launch, ["Splash", "Phone", *(["Code"] if code_screen else [])], 4000)
    await _batch(api, uid, launch, [_ev(980), _ev(981, "client:undo")], token=token)
    before = await _rows(sm)
    assert {(r.props or {}).get("launch_id") for r in before} == {launch}
    assert old_subid in {r.session_id for r in before}

    monkeypatch.setattr(s, "analytics_actor_key", ACTOR_KEY)
    monkeypatch.setattr(s, "subid_key", SUBID_KEY)
    await _batch(
        api,
        uid,
        launch,
        [_ev(982, episode_id="episode-switch-1"), _ev(983, "client:undo")],
        token=token,
        schema_version=2,
    )
    async with sm() as ss, ss.begin():
        analytics.emit(ss, "swipe_right", item_id=5, actor=uid, launch_id=launch)

    rows = await _rows(sm)
    mine = [r for r in rows if r.actor_id is not None or r.actor_kv is not None]
    others = [r for r in rows if r.actor_id is None and r.actor_kv is None]
    assert len(mine) == 3 + (4 if code_screen else 0) and others
    if code_screen:
        # Связанные строки сняли и сессию (sha256 запуска), и открытый запуск из props.
        linked = [r for r in mine if r.event_type in analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST]
        assert len(linked) == 4
        assert all(r.session_id is None and "launch_id" not in (r.props or {}) for r in linked)
    ref = analytics.launch_ref(launch)
    assert {r.launch_id for r in mine} == {ref}
    assert ref not in {launch, analytics.launch_hash(launch), old_subid}

    def idents(r: AnalyticsEvent) -> set[str]:
        """Всё, чем строку можно связать с другой: колонки и строковые props (кроме имени экрана
        и платформы — это словари, а не идентификаторы)."""
        props = r.props or {}
        vals = {r.session_id, r.launch_id, r.episode_id}
        vals |= {
            v for k, v in props.items() if isinstance(v, str) and k not in ("screen", "platform")
        }
        return {v for v in vals if v is not None}

    theirs = set().union(*(idents(r) for r in others))
    for r in mine:
        assert not idents(r) & theirs, (r.event_type, idents(r) & theirs)
    await _assert_nothing_shared(sm, launches=(launch,))


async def test_late_preauth_rows_still_link(api: httpx.AsyncClient, sm: SM, keys_on: None) -> None:
    """Tester №3: экран кода доехал публичным каналом ПОЗЖЕ первого авторизованного батча
    запуска. Ключ «связали» больше не ставится на входе — следующий батч связывает."""
    launch = "launch-v2-late-01"
    await _public(api, launch, ["Splash", "Phone"], 5000)
    uid = await _user(sm, "+79995583180")
    await _batch(api, uid, launch, [_ev(990, episode_id="episode-late-1")], schema_version=2)
    assert (
        await _rows(
            sm, AnalyticsEvent.event_type == "client:app_open", AnalyticsEvent.actor_id.is_not(None)
        )
        == []
    )
    await _public(api, launch, ["Code"], 5100)
    await _batch(api, uid, launch, [_ev(991, episode_id="episode-late-1")], schema_version=2)
    pre = await _rows(sm, AnalyticsEvent.event_type.in_(analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST))
    assert len(pre) == 5
    assert all(r.actor_id == analytics.actor_id_for(uid) for r in pre), [
        (r.event_type, r.actor_id) for r in pre
    ]
    # Связали — запуск закрыт: новые pre-auth строки этого запуска уже не связываются.
    await _public(api, launch, ["Code"], 5200)
    await _batch(api, uid, launch, [_ev(992, episode_id="episode-late-1")], schema_version=2)
    assert len(await _rows(sm, AnalyticsEvent.actor_id.is_(None))) == 2


async def test_preauth_link_gives_up_after_the_launch_window(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Окно запуска — 30 минут с его первого авторизованного батча: после него ключ «закончено»
    ставится и без привязки, и выборка по запуску больше не делается."""
    from redis.asyncio import Redis

    launch = "launch-v2-late-02"
    await _public(api, launch, ["Splash", "Phone"], 6000)
    uid = await _user(sm, "+79995583181")
    await _batch(api, uid, launch, [_ev(993)], schema_version=2)
    key = f"analytics:prelink:{analytics.launch_hash(launch)}"
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        first = float(await client.get(key) or 0)
        assert first > 0  # время первого батча, не «закончено»
        await client.set(key, str(first - 31 * 60))
        await _public(api, launch, ["Code"], 6100)
        await _batch(api, uid, launch, [_ev(994)], schema_version=2)
        assert await client.get(key) == "done"
    finally:
        await client.aclose()
    pre = await _rows(sm, AnalyticsEvent.event_type.in_(analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST))
    assert len(pre) == 5 and all(r.actor_id is None for r in pre)


async def test_crm_account_never_becomes_a_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    """Security 12.10, L-3: учётка CRM (`admin:%`) человеком в строке не становится. Структурно
    её не пускают на ручки приложения (403 вне /admin), а `emit` проверяет загруженный в сессию
    `User` без запроса в базу."""
    crm = await _user(sm, "admin:anya-v2", is_moderator=True)
    human = await _user(sm, "+79995583190")
    r = await api.post("/swipes/right", json={"item_id": 1}, headers=_auth(crm))
    assert r.status_code == 403
    async with sm() as s, s.begin():
        # Ссылки держим, как держит их `CurrentUser` на время запроса: карта сессии слабая.
        loaded = (await s.get(User, crm), await s.get(User, human))
        assert all(u is not None for u in loaded)
        analytics.emit(s, "item_withdrawn", item_id=1, actor=crm)
        analytics.emit(s, "item_withdrawn", item_id=2, actor=human)
    async with sm() as s, s.begin():
        # Не загружен в сессию — проверять нечем (структурный замок выше), запроса нет.
        analytics.emit(s, "item_withdrawn", item_id=3, actor=human)
    rows = {r.item_id: r for r in await _rows(sm)}
    assert rows[1].actor_id is None and rows[1].actor_kv is None
    assert rows[2].actor_id == analytics.actor_id_for(human)
    assert rows[3].actor_id == analytics.actor_id_for(human)


async def _mark_code(launch: str) -> None:
    """Отметка «у запуска есть строка экрана Code» — как её ставит публичный канал (волна 2):
    строки ниже пишутся мимо него, прямо в базу."""
    from redis.asyncio import Redis

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        key = analytics_api._code_mark_key(analytics.preauth_session_id(launch))
        await client.set(key, "1", ex=analytics_api._CODE_MARK_TTL)
    finally:
        await client.aclose()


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
    await _mark_code(launch)
    uid = await _user(sm, "+79995583120")
    await _batch(api, uid, launch, [_ev(820)], schema_version=2)
    assert all(r.actor_id is None for r in await _rows(sm, AnalyticsEvent.session_id == sid))

    launch = "launch-v2-pre-004"
    sid = analytics.preauth_session_id(launch)
    await _mark_code(launch)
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
        sm,
        AnalyticsEvent.launch_id == analytics.launch_ref(launch),
        AnalyticsEvent.event_type == "client:screen_view",
    )
    assert len(rows) == 10
    assert len(await _rows(sm, AnalyticsEvent.session_id == sid)) == 2


# ── Ретеншн и удаление аккаунта ─────────────────────────────────────────────────────────────


def _person_row_kw(n: int) -> dict[str, Any]:
    """Всё, что связывает строку с путём человека (снимается вместе с ним, L-1)."""
    return {
        "episode_id": f"episode-ret-{n}",
        "launch_id": f"launch-ret-{n:04d}",
        "client_at": datetime.now(UTC) - timedelta(minutes=n),
    }


def _assert_detached(row: AnalyticsEvent) -> None:
    assert (row.actor_id, row.actor_kv) == (None, analytics.ACTOR_KV_DETACHED)
    assert (row.episode_id, row.launch_id, row.client_at) == (None, None, None)


async def test_retention_detaches_at_180_and_deletes_at_365(sm: SM, keys_on: None) -> None:
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=1, **_person_row_kw(1))
        analytics.emit(s, "swipe_right", item_id=2, actor=1, **_person_row_kw(2))
        analytics.emit(s, "swipe_right", item_id=3, actor=1, **_person_row_kw(3))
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
    _assert_detached(left[2])
    assert left[3].actor_id is not None and left[3].episode_id == "episode-ret-3"
    assert left[3].launch_id == analytics.launch_ref("launch-ret-0003")
    assert left[3].client_at is not None
    # Строка, с которой привязку сняли, не становится вечной: через год её всё равно удалят.
    async with sm() as s, s.begin():
        await s.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.item_id == 2)
            .values(created_at=datetime.now(UTC) - timedelta(days=366))
        )
    await purge_session_analytics(sm, days=365, actor_days=180)
    assert {r.item_id for r in await _rows(sm)} == {3, 4}


async def test_key_rotation_detaches_rows_of_the_old_version(
    sm: SM, keys_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security 12.10, M-2: подняли `ACTOR_KV` и сменили ключ — первая же ночь отвязывает
    строки прежней версии любого возраста; строки текущей версии и уже отвязанные не трогает."""
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=1, **_person_row_kw(1))
        analytics.emit(s, "swipe_right", item_id=2, actor=1, **_person_row_kw(2))
    async with sm() as s, s.begin():
        await s.execute(
            update(AnalyticsEvent)
            .where(AnalyticsEvent.item_id == 2)
            .values(**analytics.DETACH_VALUES)
        )
    monkeypatch.setattr(analytics, "ACTOR_KV", analytics.ACTOR_KV + 1)
    monkeypatch.setattr(get_settings(), "analytics_actor_key", "rotated-actor-key-" + "c" * 32)
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=3, actor=1, **_person_row_kw(3))
    await purge_session_analytics(sm, days=365, actor_days=180)
    rows = {r.item_id: r for r in await _rows(sm)}
    _assert_detached(rows[1])  # свежая, но под старым ключом
    _assert_detached(rows[2])  # уже была отвязана — так и осталась
    assert rows[3].actor_kv == analytics.ACTOR_KV and rows[3].actor_id is not None
    assert rows[3].actor_id == analytics.actor_id_for(1)


async def test_account_deletion_unbinds_the_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None
) -> None:
    uid = await _user(sm, "+79995583130")
    other = await _user(sm, "+79995583131")
    at = datetime.now(UTC).isoformat()
    await _batch(
        api,
        uid,
        "launch-v2-del-001",
        [_ev(900, episode_id="episode-del-01", at=at)],
        schema_version=2,
    )
    async with sm() as s, s.begin():
        analytics.emit(s, "swipe_right", item_id=1, actor=uid, **_person_row_kw(1))
        analytics.emit(s, "swipe_right", item_id=2, actor=other, **_person_row_kw(2))
    mine = await _rows(sm, AnalyticsEvent.actor_id == analytics.actor_id_for(uid))
    assert len(mine) == 2 and all(r.launch_id and r.client_at for r in mine)
    await account_service.delete_account(sm, user_id=uid, storage=MemoryStorageProvider())
    rows = await _rows(sm)
    gone = analytics.actor_id_for(uid)
    assert all(r.actor_id != gone for r in rows)
    unbound = [r for r in rows if r.actor_kv == analytics.ACTOR_KV_DETACHED]
    assert len(unbound) == 2
    for r in unbound:
        _assert_detached(r)
    kept = [r for r in rows if r.item_id == 2]
    assert [r.actor_id for r in kept] == [analytics.actor_id_for(other)]
    assert kept[0].launch_id is not None and kept[0].client_at is not None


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
    api: httpx.AsyncClient, sm: SM, keys_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79995583140")
    mod = await _user(sm, "+79995583141", is_moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # сырой поток — супер-админу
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


async def test_crm_raw_events_are_for_the_super_admin_only(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Шаг 3а, п. 6: в сыром потоке `session_id` и props — его видит только супер-админ.
    Модератор (и приглашённая учётка CRM) получает 403; остальные ручки раздела ему открыты."""
    owner = await _user(sm, "+79995583142", is_moderator=True)
    mod = await _user(sm, "+79995583143", is_moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", owner)
    r = await api.get("/admin/analytics/events", headers=_auth(mod))
    assert r.status_code == 403 and r.json()["error"] == "forbidden"
    assert (await api.get("/admin/analytics/events", headers=_auth(owner))).status_code == 200
    for path in ("summary", "audience", "paid", "payback", "money", "funnels"):
        got = await api.get(f"/admin/analytics/{path}", headers=_auth(mod))
        assert got.status_code == 200, (path, got.text)


async def test_crm_activity_counts_shop_and_ignores_daily_looks(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """DAU видит человека, который жил только в ленте Shop, и не видит того, у кого был лишь
    автоподбор образа дня; «образов собрано» — только свои; свайпы за 7 дней — по журналам
    решений, Даром и Shop отдельно (шаг 3а): анонимные события `swipe_*` больше не источник."""
    shopper = await _user(sm, "+79995583150")
    daily = await _user(sm, "+79995583151")
    mod = await _user(sm, "+79995583152", is_moderator=True)
    async with sm() as s, s.begin():
        s.add(ShopInteraction(user_id=shopper, outcome=ShopInteractionOutcome.HEART, lane="ADULT"))
        s.add(Look(user_id=daily, title="Образ дня", daily_on=date.today(), kind="daily"))
        s.add(Look(user_id=shopper, title="Свой"))
        for _ in range(2):
            s.add(
                ItemInteraction(
                    user_id=shopper,
                    category_key="TOPS",
                    group_key="TOPS",
                    outcome=InteractionOutcome.SKIP,
                )
            )
        # Анонимные события свайпов в счёт не идут (тот же день, другой источник).
        analytics.emit(s, "swipe_left", item_id=777)
        analytics.emit(s, "swipe_right", item_id=778)
    summary = (await api.get("/admin/analytics/summary", headers=_auth(mod))).json()
    assert summary["dau_today"] == 1
    assert (summary["swipes_7d_take"], summary["swipes_7d_skip"]) == (0, 2)
    assert (summary["shop_swipes_7d_heart"], summary["shop_swipes_7d_skip"]) == (1, 0)
    audience = (await api.get("/admin/analytics/audience", headers=_auth(mod))).json()
    assert (audience["looks_total"], audience["look_users"]) == (1, 1)


def _msk(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), tzinfo=ZoneInfo(activity.TZ))


def _load_script(name: str) -> Any:
    """Скрипт из backend/scripts как модуль (рядом лежат его соседи: core → liveness)."""
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    return importlib.import_module(name)


async def test_active_people_one_definition_everywhere(
    api: httpx.AsyncClient,
    sm: SM,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Tester 12.10, HIGH №1: активные за день / 7 / 30 дней — одно число в CRM (главная и
    «Окупаемость»), в `services/activity.py` и в SQL `liveness_dump.py`. Окна — скользящие
    московские дни (не 7×24 часа от «сейчас»); Даром — из журнала решений; без посевных, учёток
    CRM, номеров команды и автоподбора образа дня."""
    today = msk_today()
    a = await _user(sm, "+79995583201")  # Shop сегодня → день, 7, 30
    b = await _user(sm, "+79995583202")  # смахнула Даром в D−6, 00:01 МСК → 7, 30
    c = await _user(sm, "+79995583203")  # свой образ в D−7, 23:59 МСК → только 30
    e = await _user(sm, "+79995583204")  # вещь в шкаф в D−29, 00:01 МСК → только 30
    f = await _user(sm, "+79995583205")  # примерка в D−30, 23:59 МСК → никуда
    daily = await _user(sm, "+79995583206")  # только образ дня сегодня → никуда
    seed = await _user(sm, "seed:v2-activity", is_seed=True)  # посев сегодня → только с SEED
    crm = await _user(sm, "admin:v2-activity", is_moderator=True)  # учётка CRM → никуда
    team = await _user(sm, activity.TEAM_PHONES[0])  # номер команды → никуда
    mod = await _user(sm, "+79995583209", is_moderator=True)
    now_msk = _msk(today, 0, 1)
    async with sm() as s, s.begin():
        s.add(ShopInteraction(user_id=a, outcome=ShopInteractionOutcome.HEART, lane="ADULT"))
        s.add(
            ItemInteraction(
                user_id=b,
                category_key="TOPS",
                group_key="TOPS",
                outcome=InteractionOutcome.SKIP,
                created_at=_msk(today - timedelta(days=6), 0, 1),
            )
        )
        s.add(Look(user_id=c, title="Свой", created_at=_msk(today - timedelta(days=7), 23, 59)))
        s.add(
            WardrobeItem(
                user_id=e,
                source_type=WardrobeSourceType.OWN,
                original_photo_key="w/e.jpg",
                created_at=_msk(today - timedelta(days=29), 0, 1),
            )
        )
        s.add(
            TryonCredit(
                user_id=f,
                wallet=CreditWallet.TRYON,
                type=TryonCreditType.SPEND,
                amount=-1,
                idempotency_key="v2-activity-spend",
                created_at=_msk(today - timedelta(days=30), 23, 59),
            )
        )
        s.add(
            Look(user_id=daily, title="Образ дня", daily_on=today, kind="daily", created_at=now_msk)
        )
        s.add(ShopInteraction(user_id=seed, outcome=ShopInteractionOutcome.SKIP, lane="ADULT"))
        s.add(ShopOutIntent(user_id=crm))
        s.add(
            ItemInteraction(
                user_id=team,
                category_key="TOPS",
                group_key="TOPS",
                outcome=InteractionOutcome.FAVORITE,
            )
        )
    want = (1, 2, 4)  # день, 7 дней, 30 дней

    # 1. Модуль.
    async with sm() as s:
        last = (await activity.active_by_day(s, days=1))[-1]
        assert (last.day, last.dau, last.wau, last.mau) == (today, *want)
        assert await activity.active_users(s, days=7) == want[1]
        assert await activity.active_users(s, days=30) == want[2]
        with_seed = (await activity.active_by_day(s, days=1, with_seed=True))[-1]
        assert (with_seed.dau, with_seed.wau, with_seed.mau) == (2, 3, 5)

    # 2. CRM: главная (день, 7 дней) и «Окупаемость» (7 и 30 дней действиями).
    h = _auth(mod)
    summary = (await api.get("/admin/analytics/summary", headers=h)).json()
    assert (summary["dau_today"], summary["wau_7d"]) == want[:2]
    assert summary["dau_series"][-1] == {"day": str(today), "count": want[0]}
    assert len(summary["dau_series"]) == 14
    seeded = (await api.get("/admin/analytics/summary?include_seed=true", headers=h)).json()
    assert (seeded["dau_today"], seeded["wau_7d"]) == (2, 3)
    for days, n in ((7, want[1]), (30, want[2])):
        pay = (await api.get(f"/admin/analytics/payback?days={days}", headers=h)).json()
        assert pay["active_users"] == n, days
        # «Открывали приложение» — отдельное число под честным именем; `mau` — его старое имя.
        assert pay["mau"] == pay["app_openers"]

    # 3. Скрипт: тот же SQL исполняется в терминале контейнера.
    url = sm.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("SEED", raising=False)
    monkeypatch.setenv("DAYS", "14")
    liveness = _load_script("liveness_dump")
    capsys.readouterr()
    assert await liveness.main() == 0
    out = json.loads(capsys.readouterr().out)
    day = out["active_by_day"][-1]
    assert (day["day"], day["dau"], day["wau"], day["mau"]) == (str(today), *want)
    assert out["actions_7d"]["active_users"] == want[1]
    assert out["actions_30d"]["active_users"] == want[2]
    kinds = {k["key"]: k["events"] for k in out["actions_30d"]["by_kind"]}
    assert (kinds["shop_heart"], kinds["darom_skip"], kinds["look_create"]) == (1, 1, 1)

    # core_users_dump берёт те же действия: смоук, что его SQL жив после переезда.
    monkeypatch.setenv("MIN_DAYS", "1")
    core = _load_script("core_users_dump")
    assert await core.main() == 0
    people = json.loads(capsys.readouterr().out)
    assert people["meta"]["count_total"] >= 2


# ── Шаг 3а: одно правило «кого считаем» во всех ручках, `money` и скриптах ─────────────────────

_DEMO_PHONE = "+79995583299"


async def test_one_rule_who_counts_everywhere(
    api: httpx.AsyncClient,
    sm: SM,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Шаг 3а, п. 7: один набор людей → одни и те же активные за 1 / 7 / 30 дней в `/summary`,
    `/payback`, `/money`, `activity` и `liveness_dump.py` (и за текущий месяц в «Деньгах»,
    `/admin/money/features`); `/audience` и `/paid` не считают
    исключённых. Вне счёта: посевной, учётка CRM, модератор с обычным номером, демо-аккаунт
    ревью сторов, номер команды; автоподбор образа дня — не действие. Удалённый: его прошлые
    действия в активности есть, во «всего людей сейчас» — нет."""
    monkeypatch.setattr(get_settings(), "demo_login_phone", _DEMO_PHONE)
    today = msk_today()
    now = datetime.now(UTC)
    normal = await _user(sm, "+79995583290")  # примерка сегодня → день, 7, 30
    shopper = await _user(sm, "+79995583291")  # сердечко Shop 5 дней назад → 7, 30
    gone = await _user(sm, "+79995583292", deleted_at=now)  # сердечко Shop 10 дней назад → 30
    daily = await _user(sm, "+79995583293")  # только образ дня сегодня → никуда
    excluded = {
        "посевной": await _user(sm, "seed:v2-one-rule", is_seed=True),
        "учётка CRM": await _user(sm, "admin:v2-one-rule", is_moderator=True),
        "модератор": await _user(sm, "+79995583298", is_moderator=True),
        "демо-аккаунт": await _user(sm, _DEMO_PHONE),
        "команда": await _user(sm, activity.TEAM_PHONES[1]),
    }
    mod = await _user(sm, "+79995583297", is_moderator=True)  # смотрит CRM, сам ничего не делает

    def heart(uid: int, at: datetime) -> ShopInteraction:
        return ShopInteraction(
            user_id=uid, outcome=ShopInteractionOutcome.HEART, lane="ADULT", created_at=at
        )

    def credit(uid: int, type_: TryonCreditType, amount: int) -> TryonCredit:
        return TryonCredit(
            user_id=uid,
            wallet=CreditWallet.TRYON,
            type=type_,
            amount=amount,
            idempotency_key=f"one-rule-{type_.value}-{uid}",
        )

    async with sm() as s, s.begin():
        for uid in (normal, *excluded.values()):
            s.add(credit(uid, TryonCreditType.WELCOME_GRANT, 3))
            s.add(credit(uid, TryonCreditType.SPEND, -1))
        for uid in excluded.values():
            s.add(heart(uid, now))
        s.add(heart(shopper, now - timedelta(days=5)))
        s.add(heart(gone, now - timedelta(days=10)))
        s.add(Look(user_id=daily, title="Образ дня", daily_on=today, kind="daily", created_at=now))
    want = (1, 2, 3)  # день, 7 дней, 30 дней: normal; + shopper; + gone

    # 1. Модуль.
    async with sm() as s:
        last = (await activity.active_by_day(s, days=1))[-1]
        assert (last.dau, last.wau, last.mau) == want
        got = [await activity.active_users(s, days=d) for d in (1, 7, 30)]
        assert tuple(got) == want
        seeded = (await activity.active_by_day(s, days=1, with_seed=True))[-1]
        assert (seeded.dau, seeded.wau, seeded.mau) == (2, 3, 4)  # посевной — только с SEED

    h = _auth(mod)
    # 2. «Обзор»: активные и свайпы — те же люди.
    summary = (await api.get("/admin/analytics/summary", headers=h)).json()
    assert (summary["dau_today"], summary["wau_7d"]) == want[:2]
    assert (summary["shop_swipes_7d_heart"], summary["shop_swipes_7d_skip"]) == (1, 0)

    # 3. «Окупаемость» и «Себестоимость».
    for days, n in ((7, want[1]), (30, want[2])):
        pay = (await api.get(f"/admin/analytics/payback?days={days}", headers=h)).json()
        assert pay["active_users"] == n, days
        # Пришедшие за окно — люди в счёте с живым аккаунтом: normal, shopper, daily.
        assert pay["new_users"] == 3, days
    money_out = (await api.get("/admin/analytics/money", headers=h)).json()
    assert money_out["active_users_30d"] == want[2]
    # «Деньги» по месяцам: те же люди, окно — текущий календарный месяц по Москве. Кто в него
    # попал, зависит от сегодняшней даты (5 и 10 дней назад могут быть прошлым месяцем).
    month_key = today.strftime("%Y-%m")
    in_month = [
        at
        for at in (now, now - timedelta(days=5), now - timedelta(days=10))
        if at.astimezone(ZoneInfo(activity.TZ)).strftime("%Y-%m") == month_key
    ]
    features = (await api.get("/admin/money/features?months=1", headers=h)).json()
    assert features["months"] == [month_key] == [features["current_month"]]
    assert features["active_users"] == [len(in_month)]

    # 4. «Люди»: всего сейчас — без исключённых и без удалённого; примерка — только normal.
    audience = (await api.get("/admin/analytics/audience", headers=h)).json()
    assert audience["users_total"] == 3
    assert (audience["tryon_item_users"], audience["tryon_item_total"]) == (1, 1)
    versions = audience["version_breakdown"]
    assert sum(r["users_total"] for r in versions) == 3
    assert sum(r["active_7d"] for r in versions) == 2  # normal и shopper

    # 5. «Платные»: бесплатное, траты и плательщики — только normal.
    paid = (await api.get("/admin/analytics/paid", headers=h)).json()
    tryon = next(w for w in paid["wallets"] if w["key"] == "tryon")
    everyone = next(p for p in tryon["people"] if p["platform"] == "all")
    assert (everyone["granted_free"], everyone["used_free"]) == (1, 1)
    assert [(w["spends"], w["spenders"]) for w in tryon["windows"]] == [(1, 1)] * 3

    # 6. Скрипт: тот же SQL в терминале контейнера, тот же демо-номер из настроек.
    url = sm.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("SEED", raising=False)
    monkeypatch.setenv("DAYS", "14")
    liveness = _load_script("liveness_dump")
    capsys.readouterr()
    assert await liveness.main() == 0
    out = json.loads(capsys.readouterr().out)
    day = out["active_by_day"][-1]
    assert (day["dau"], day["wau"], day["mau"]) == want
    assert (out["actions_7d"]["active_users"], out["actions_30d"]["active_users"]) == want[1:]


def _own_people_filters(path: Path, *, only: str | None = None) -> list[str]:
    """Свои условия «кого считаем» в исходнике: флаги и телефон пользователя в ORM, префикс
    учёток CRM, номера команды, демо-номер, те же слова в строках SQL. Докстринги и комментарии
    не в счёт (в них правило объясняется словами). `only` — только эта функция модуля."""
    import ast

    tree: ast.AST = ast.parse(path.read_text())
    if only is not None:
        tree = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == only)
    docs: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            if isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
    bad: list[str] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "User"
            and node.attr in {"is_seed", "is_moderator", "phone"}
        ):
            bad.append(f"{line}: User.{node.attr}")
        elif isinstance(node, ast.Attribute) and node.attr == "demo_login_phone":
            bad.append(f"{line}: demo_login_phone")
        elif isinstance(node, ast.Name) and node.id in {"ADMIN_PHONE_PREFIX", "TEAM_PHONES"}:
            bad.append(f"{line}: {node.id}")
        elif isinstance(node, ast.alias) and node.name in {"ADMIN_PHONE_PREFIX", "TEAM_PHONES"}:
            bad.append(f"{line}: import {node.name}")
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docs
            and any(w in node.value for w in ("is_seed", "is_moderator", "admin:"))
        ):
            bad.append(f"{line}: {node.value[:40]!r}")
    return bad


def test_crm_has_no_own_who_counts_filters() -> None:
    """Шаг 3а, п. 7 (замок): в ручках аналитики CRM и в «Платных» нет своих фильтров людей —
    только `activity` (`counted_user_ids`, `seed_user_ids`). Свои копии и разъехались до 12.10."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    for rel in ("api/admin_analytics.py", "services/paid_analytics.py"):
        assert _own_people_filters(app_dir / rel) == [], rel
    # Страница «Ликвидность» (метрика №1): SQL живёт в `services/analytics.py` (tester M-1).
    liquidity = _own_people_filters(app_dir / "services/analytics.py", only="liquidity_cohort_sql")
    assert liquidity == []


def test_demo_phone_goes_into_sql_only_if_it_is_a_phone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Демо-номер приходит из env и уходит в SQL литералом — только `+` и 6–15 цифр; негодный
    не вставляется, а предупреждение пишется один раз (без самого номера)."""
    s = get_settings()
    activity._phone_literal.cache_clear()
    monkeypatch.setattr(s, "demo_login_phone", "")
    assert activity.counted_where().count("'+") == len(activity.TEAM_PHONES)
    monkeypatch.setattr(s, "demo_login_phone", _DEMO_PHONE)
    assert f"'{_DEMO_PHONE}'" in activity.counted_where()
    assert "is_moderator = false" in activity.counted_where(with_seed=True)
    bad = "+7999' OR '1'='1"
    for raw in (bad, "+7999１２３４５６７", "79995583299\n", "+7 999 558 32 99", "+1234"):
        caplog.clear()
        monkeypatch.setattr(s, "demo_login_phone", raw)
        with caplog.at_level(logging.WARNING, logger="app.services.activity"):
            sql = activity.counted_where() + activity.counted_where()
        assert raw not in sql and "OR '1'" not in sql, raw
        assert sql.count("'+") == 2 * len(activity.TEAM_PHONES), raw
        warns = [r for r in caplog.records if "DEMO_LOGIN_PHONE" in r.getMessage()]
        assert len(warns) == 1 and raw not in warns[0].getMessage(), raw
    activity._phone_literal.cache_clear()


def test_every_action_is_labelled_and_grouped() -> None:
    """Список действий — источник выгрузок (`liveness_dump.py` берёт `ACTION_GROUP[k]` и
    `ACTION_WHAT[k]` для каждого ключа): новый вид без подписи уронил бы скрипт на проде."""
    keys = [k for k, _label, _sql in activity.ACTIONS]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(activity.ACTION_GROUP) == set(activity.ACTION_WHAT)
    assert set(activity.SWIPE_KEYS) <= set(keys)
    assert {"deal_giver_confirm", "deal_receiver_confirm"} <= set(keys)
    assert activity.ACTION_GROUP["deal_receiver_confirm"] == "Даром"
    with pytest.raises(ValueError, match="нет таких действий"):
        activity.raw_union_sql(kinds=["swipe_right"])


async def test_deal_steps_are_actions_but_auto_settle_is_not(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Шаг 3а, п. 5: «Я отдала» и «Я забрала» — действия своих людей. Автозачёт через 72 ч тоже
    штампует `receiver_confirmed_at` (T6), но кнопку никто не жал: человеком это не считается,
    как и решение модератора по спору. На «Обзоре» сделки — только между людьми в счёте."""
    from app.models.deal import Deal
    from app.models.enums import DealSettledBy, DealStatus

    now = datetime.now(UTC)
    old = now - timedelta(days=40)
    giver = await _user(sm, "+79995583280")
    by_hand = await _user(sm, "+79995583281")  # нажала «Я забрала» вчера
    silent = await _user(sm, "+79995583282")  # молчала: автозачёт сегодня
    disputed = await _user(sm, "+79995583283")  # спор решил модератор сегодня
    seed = await _user(sm, "seed:v2-deals", is_seed=True)
    mod = await _user(sm, "+79995583284", is_moderator=True)
    async with sm() as s, s.begin():
        cat = Category(key="TOPS_DEALS", name="Топы", base_price_points=9, group_key="TOPS")
        s.add(cat)
        await s.flush()
        items = []
        for owner in (giver, giver, giver, seed):
            it = Item(
                owner_id=owner,
                category_id=cat.id,
                photos=["items/x.jpg"],
                title="Топ",
                status=ItemStatus.HANDED_OVER,
                condition=ItemCondition.GOOD,
                price_points=7,
                district="Хамовники",
                created_at=old,
            )
            s.add(it)
            items.append(it)
        await s.flush()
        day = timedelta(days=1)
        common = {"giver_id": giver, "status": DealStatus.COMPLETED}
        s.add_all(
            [
                Deal(
                    item_id=items[0].id,
                    receiver_id=by_hand,
                    created_at=now - 3 * day,
                    accepted_at=now - 3 * day,
                    giver_confirmed_at=now - 2 * day,
                    receiver_confirmed_at=now - day,
                    settled_by=DealSettledBy.RECEIVER,
                    settled_at=now - day,
                    **common,
                ),
                Deal(
                    item_id=items[1].id,
                    receiver_id=silent,
                    created_at=old,
                    accepted_at=old,
                    giver_confirmed_at=old,
                    receiver_confirmed_at=now,
                    settled_by=DealSettledBy.AUTO,
                    settled_at=now,
                    **common,
                ),
                Deal(
                    item_id=items[2].id,
                    receiver_id=disputed,
                    created_at=old,
                    accepted_at=old,
                    giver_confirmed_at=old,
                    disputed_at=old,
                    settled_by=DealSettledBy.ADMIN,
                    settled_at=now,
                    **common,
                ),
                # Посевная вещь, которую попросил живой человек: не рынок, на «Обзоре» её нет.
                Deal(
                    item_id=items[3].id,
                    giver_id=seed,
                    receiver_id=by_hand,
                    status=DealStatus.REQUESTED,
                ),
            ]
        )

    async with sm() as s:
        rows = (
            await s.execute(
                text(
                    activity.actions_sql(
                        since=activity.day_start_sql(60),
                        kinds=("deal_giver_confirm", "deal_receiver_confirm"),
                    )
                )
            )
        ).all()
        today_active = await activity.active_users(s, days=1)
    assert sorted((r.kind, r.uid) for r in rows) == sorted(
        [
            ("deal_giver_confirm", giver),
            ("deal_giver_confirm", giver),
            ("deal_giver_confirm", giver),
            ("deal_receiver_confirm", by_hand),
        ]
    )
    # Сегодня: только живая заявка by_hand на посевную вещь. Автозачёт silent и вердикт
    # модератора по disputed действиями не стали.
    assert today_active == 1

    summary = (await api.get("/admin/analytics/summary", headers=_auth(mod))).json()
    got = (
        summary["deals_7d_requested"],
        summary["deals_7d_accepted"],
        summary["deals_7d_completed"],
    )
    assert got == (1, 1, 3)  # заявка и принятие by_hand; переданы все три (любым путём)
    seeded = (
        await api.get("/admin/analytics/summary?include_seed=true", headers=_auth(mod))
    ).json()
    assert seeded["deals_7d_requested"] == 2


async def test_liquidity_page_and_card_count_the_same_items(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester M-1 (шаг 3а): страница «Ликвидность» (метрика №1) и карточка на «Обзоре» за одни 14
    дней считают одни и те же вещи — только людей в счёте. Вещь владельца-модератора с живым
    номером, номера команды, демо-аккаунта, учётки CRM и посевная — ни там, ни там."""
    monkeypatch.setattr(get_settings(), "demo_login_phone", _DEMO_PHONE)
    now = datetime.now(UTC)
    owners = [
        await _user(sm, "+79995583270", city="Казань"),  # единственный в счёте
        await _user(sm, "+79995583271", is_moderator=True, city="Казань"),
        await _user(sm, activity.TEAM_PHONES[0], city="Казань"),
        await _user(sm, _DEMO_PHONE, city="Казань"),
        await _user(sm, "admin:v2-liquidity", is_moderator=True, city="Казань"),
        await _user(sm, "seed:v2-liquidity", is_seed=True, city="Казань"),
    ]
    viewer = await _user(sm, "+79995583272", is_moderator=True)
    async with sm() as s, s.begin():
        cat = Category(key="TOPS_LIQ", name="Топы", base_price_points=9, group_key="TOPS")
        s.add(cat)
        await s.flush()
        for owner in owners:
            s.add(
                Item(
                    owner_id=owner,
                    category_id=cat.id,
                    photos=["items/x.jpg"],
                    title="Топ",
                    status=ItemStatus.HANDED_OVER,
                    condition=ItemCondition.GOOD,
                    price_points=7,
                    district="Хамовники",
                    # Созревшая когорта: карточка берёт только активированные раньше 72 ч назад.
                    activated_at=now - timedelta(days=5),
                )
            )
    # Передана через сутки после активации. Мимо ORM: `lifecycle` штампует `terminal_at = now`.
    async with sm() as s, s.begin():
        await s.execute(update(Item).values(terminal_at=now - timedelta(days=4)))
    h = _auth(viewer)
    summary = (await api.get("/admin/analytics/summary", headers=h)).json()
    page = (await api.get("/admin/analytics/liquidity", headers=h)).json()
    card = (summary["liquidity_14d_activated"], summary["liquidity_14d_handed_over_72h"])
    rows = (sum(r["items_activated"] for r in page), sum(r["handed_over_72h"] for r in page))
    assert card == rows == (1, 1)


async def test_payback_and_paid_see_the_same_payers(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester M-2 и L-2 (шаг 3а): покупки, примерки и вещи номера команды и модератора не входят
    ни в «Платные», ни в «Окупаемость», и плательщики с выручкой в обеих ручках одни и те же.
    «Открывали приложение» в «Окупаемости» — то же окно, что у активных (D−29…D при 30 днях)."""
    import uuid

    from app.models.enums import PaymentStatus
    from app.models.payment import Payment
    from app.models.tryon_result import TryOnResult

    today = msk_today()
    buyer = await _user(sm, "+79995583260", last_app_seen_on=today - timedelta(days=29))
    team = await _user(sm, activity.TEAM_PHONES[0], last_app_seen_on=today)
    owner = await _user(sm, "+79995583261", is_moderator=True, last_app_seen_on=today)
    old_opener = await _user(sm, "+79995583262", last_app_seen_on=today - timedelta(days=30))
    viewer = await _user(sm, "+79995583263", is_moderator=True)
    assert old_opener

    def payment(uid: int, key: str, rub: int) -> Payment:
        return Payment(
            id=str(uuid.uuid4()),
            user_id=uid,
            product_key=key,
            amount_rub=rub,
            credits=10,
            status=PaymentStatus.SUCCEEDED,
            channel="app",
        )

    async with sm() as s, s.begin():
        cat = Category(key="TOPS_PAY", name="Топы", base_price_points=9, group_key="TOPS")
        s.add(cat)
        await s.flush()
        s.add_all(
            [
                payment(buyer, "tryon_10", 249),
                payment(buyer, "look_5", 399),
                payment(team, "tryon_10", 249),  # тестовая покупка с номера команды
                payment(owner, "look_5", 399),  # и с личного аккаунта модератора
            ]
        )
        for uid in (buyer, team, owner):
            s.add(TryOnResult(user_id=uid, item_id=None, result_key=f"t/pay-{uid}"))
            s.add(
                Item(
                    owner_id=uid,
                    category_id=cat.id,
                    photos=["items/x.jpg"],
                    title="Топ",
                    status=ItemStatus.ACTIVE,
                    condition=ItemCondition.GOOD,
                    price_points=7,
                    district="Хамовники",
                )
            )
    h = _auth(viewer)
    pay = (await api.get("/admin/analytics/payback?days=30", headers=h)).json()
    paid = (await api.get("/admin/analytics/paid", headers=h)).json()
    month = {w["key"]: w["windows"][1] for w in paid["wallets"]}  # окна 7, 30, всё
    assert month["tryon"]["days"] == 30
    assert (pay["tryon_payers"], pay["tryon_payments_rub"]) == (1, 249)
    assert (month["tryon"]["payers"], month["tryon"]["revenue_rub"]) == (1, 249)
    assert (pay["look_payers"], pay["look_payments_rub"]) == (1, 399)
    assert (month["look"]["payers"], month["look"]["revenue_rub"]) == (1, 399)
    assert (pay["tryons"], pay["items_uploaded"]) == (1, 1)  # только buyer
    # Открывавшие за 30 московских дней: buyer (D−29); old_opener (D−30) уже вне окна, команда и
    # модератор вне счёта.
    assert pay["app_openers"] == pay["mau"] == 1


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
    # Tester №8: после привязки доехали ещё pre-auth строки того же запуска (повторный запуск
    # экрана кода, ретрай очереди). Они без человека, но тот же запуск — и считаются им же, а не
    # вторым: ссылка в колонке связанных и `session_id` несвязанных — один хэш.
    await _public(api, "launch-v2-fun-001", ["Phone", "Code"], 3200)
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


# ── Волна 2: схемы всех клиентских типов ─────────────────────────────────────────────────────

#: Props, которые мобилка шлёт сегодня (сверка с `track(...)` в mobile/src 12.10), плюс контракт
#: волны 2 и старые бандлы. Каждый обязан пройти схему без потерь и без вырезания.
MOBILE_PAYLOADS: list[tuple[str, dict[str, Any] | None]] = [
    (
        "client:session_end",
        {
            "swipes_take": 3,
            "swipes_skip": 7,
            "feed_mode": "all",
            "screens_visited_count": 4,
            "duration_sec": 61,
            "media_retry": 0,
            "media_fail": 1,
            "sw_shop": 12,
            "sw_kids": 0,
            "sw_free": 10,
        },
    ),
    # Марафонский заход: свайпов больше 10 000 — событие живёт (tester 12.10, LOW-2).
    ("client:session_end", {"duration_sec": 9000, "sw_shop": 12_000}),
    ("client:session_end", {"swipes_take": 0, "swipes_skip": 0, "feed_mode": "kids"}),
    ("client:screen_view", {"screen": "ShopProduct"}),
    ("client:feed_opened", None),
    ("client:deck_exhausted", None),
    ("client:kids_mode_toggled", {"on": True}),
    ("client:tryon_viewed", None),
    ("client:undo", None),
    ("client:app_open", None),
    ("client:daily_seen", {"state": "rotation_exhausted", "count": 0, "own": 2}),
    ("client:daily_seen", {"state": "absent", "count": 0, "own": 0}),
    ("client:push_primer_shown", {"trigger": "first_item"}),
    ("client:push_primer_shown", {"trigger": "onboarding_wait"}),
    ("client:push_primer_shown", {"trigger": "shop_heart", "kind": "ask", "step": 1, "cycle": 0}),
    ("client:push_permission", {"granted": False, "trigger": "banner"}),
    (
        "client:push_permission",
        {"trigger": "shop_heart", "step": 0, "cycle": 1, "via": "swipe", "granted": True},
    ),
    ("client:push_ask_decline", {"step": 2, "cycle": 0, "via": "button"}),
    (
        "client:push_settings_open",
        {"trigger": "shop_heart", "step": 1, "cycle": 0, "via": "button"},
    ),
    ("client:push_opened", {"event_type": "deal:requested"}),
    ("client:push_opened", {"event_type": "shop:price_drop"}),
    # Трёхчастный тип: прежний шаблон его ронял.
    ("client:push_opened", {"event_type": "item:moderated:rejected"}),
    ("client:push_registered", {"platform": "ios"}),
    ("client:claim_stub", {"event": "shown", "first": True, "shown_ms": 0}),
    (
        "client:claim_stub",
        {"event": "dismissed", "first": False, "shown_ms": 8000, "reason": "nav"},
    ),
    ("client:banner_shown", {"banner": "push", "action": "settings"}),
    ("client:banner_shown", {"banner": "update"}),
    ("client:ota_reload_failed", {"reason": "watchdog"}),
    ("client:ota_update", {"stage": "applied", "cold": True, "ms": 2300}),
    (
        "client:wardrobe_home",
        {
            "state": "seed",
            "items_bucket": "1-2",
            "own_bucket": "1-2",
            "shop_bucket": "0",
            "variant": "b",
            "segment": "items",
            "looks_bucket": "12+",
        },
    ),
    ("client:wardrobe_sort", {"event": "opened", "deck_size": 14}),
    ("client:wardrobe_sort", {"event": "give", "position": 3}),
    (
        "client:wardrobe_sort",
        {
            "event": "ended",
            "reason": "filled",
            "seen": 9,
            "kept": 6,
            "given": 3,
            "undos": 1,
            "exhausted": False,
            "pile": 3,
            "duration_sec": 140,
        },
    ),
    ("client:wardrobe_add_camera", {"own": True, "outcome": "denied_camera"}),
    ("client:wardrobe_add_camera", {"own": False, "outcome": "to_gallery"}),
    ("client:shop_card_tap", {"source": "look"}),
    ("client:shop_swipe_left", {}),
    (
        "client:shop_filter_applied",
        {
            "categories": 2,
            "sizes": 1,
            "price_max": 3000,
            "stores": 0,
            "colors": 1,
            "details": 2,
            "q": 0,
        },
    ),
    ("client:shop_view", {"position": "kids", "source": "switcher"}),
    ("client:shop_look_card_shown", {"own_items": 1, "saved_items": 2, "shop_items": 1}),
    ("client:shop_look_card_tryon", {"saved_items_added": 1}),
    ("client:shop_look_card_skip", {}),
    ("client:post_look_open", {"source": "deferred"}),
    ("client:post_look_tryon", None),
    (
        "client:paywall",
        {"wallet": "tryon", "event": "shown", "trigger": "open_zero", "cassa": True},
    ),
    ("client:paywall", {"wallet": "look", "event": "pack_selected", "pack": "look_5"}),
    ("client:paywall", {"wallet": "tryon", "event": "closed"}),
    ("client:episode_start", {"cold": False}),
    ("client:feed_switch", {"from": "free", "to": "kids", "via": "sheet"}),
    ("client:deck_end", {"feed": "shop"}),
    ("client:product_open", {"source": "favorites"}),
    ("client:tryon_photo_picked", {"source": "gallery", "subject": "product"}),
    ("client:look_tryon_result_viewed", {"partial": False}),
    ("client:chat_open", {"role": "receiver"}),
    # Таргеты нажатий: со своими полями и без.
    ("client:tap", {"target": "wardrobe_add_photo", "source": "gallery_single"}),
    ("client:tap", {"target": "wardrobe_item_open", "source": "deck"}),
    ("client:tap", {"target": "daily_compose", "source": "header"}),
    ("client:tap", {"target": "daily_own_open", "source": "looks_grid"}),
    ("client:tap", {"target": "look_build_from_item", "source": "looks_empty"}),
    ("client:tap", {"target": "wardrobe_segment", "from": "looks", "to": "items", "looks": 2}),
    ("client:tap", {"target": "kids_chip"}),
    ("client:tap", {"target": "kids_chip", "on": True}),
    *(
        ("client:tap", {"target": t})
        for t in (
            "upload_start",
            "filter_open",
            "search_open",
            "refine_open",
            "search_divider_more",
            "tryon_open",
            "look_tryon_open",
            "profile_open",
            "kids_layer_open",
            "wardrobe_add_open",
            "daily_look_open",
            "daily_add",
            "daily_pick_model",
            "daily_empty_compose",
            "daily_retry",
            "daily_look_promo_add",
            "push_banner",
            "update_banner",
            "wardrobe_sort_open",
            "wardrobe_sort_give",
            "chat_open",
        )
    ),
]

# SWAP 2.0, волна 0 (§3.9): события клиента 2.0 — заведены заранее, мобилка 2.0 шлёт их по волнам.
MOBILE_PAYLOADS += [
    ("client:onboarding_step", {"step": 3, "t": "5_15"}),
    ("client:onboarding_photo", {"ok": False, "reason": "dark"}),
    ("client:reveal_shown", {"kind": "video"}),
    (
        "client:reveal_reaction",
        {"reaction": "meh", "reasons": "fit,color", "layout": 1, "t": "lt5"},
    ),
    ("client:today_open", {"open_count": 2, "cached": False, "source": "fresh"}),
    ("client:look_shown", {"kind": "daily", "has_shop_slot": True, "shop_slot": "missing"}),
    ("client:look_reaction", {"kind": "week", "reaction": "like", "surface": "today"}),
    (
        "client:wall_shown",
        {"trigger": "openings", "open_count": 3, "plan": "free", "zero_liked": False},
    ),
    ("client:wall_dismissed", {"trigger": "openings"}),
    ("client:tryon_counter_shown", {"left": 2, "total": 4, "surface": "feed"}),
    ("client:new_item_rendered", {"reserve": True, "own_item_n": 3}),
    ("client:video_played", {"kind": "week"}),
    ("client:feed_view", {"bucket": "lt05", "gesture": "scroll", "source": "feed"}),
    ("client:stylist_open", {"entry": "style"}),
    ("client:stylist_send", {"kind": "chip"}),
    ("client:stylist_answer", {"model": "haiku"}),
    ("client:stylist_report", {"reason": "wrong"}),
    ("client:mood_step", {"step": 5}),
    ("client:mood_built", None),
    ("client:mood_refine", {"kind": "plant"}),
    ("client:stars_set", {"has_year": True}),
    ("client:stars_tryon", None),
    ("client:subscription_wall", {"trigger": "tryon", "plan": "basic"}),
    ("client:subscription_start", {"plan": "pro"}),
    ("client:subscription_cancel", None),
    ("client:fit_set", None),
    ("client:consent_renewed", None),
    # Волна 2: Шкаф и шторка «В магазин».
    ("client:wardrobe_open", {"stage": "few", "own": 2, "shop": 14}),
    ("client:wardrobe_half", {"half": "shop"}),
    ("client:wardrobe_missing_shown", None),
    ("client:wardrobe_missing_tap", None),
    ("client:wardrobe_ladder_tap", None),
    ("client:wardrobe_compose_start", {"from": "item"}),
    ("client:shop_go_sheet", {"surface": "feed2"}),
    # Волна 3.
    ("client:stars_manual", None),
    ("client:stars_boundary", None),
    ("client:stars_card_open", {"from": "after_set"}),
    ("client:stars_missing_tap", None),
    ("client:mood_resume", None),
    ("client:mood_reset", None),
    ("client:mood_reaction", {"value": "meh"}),
    # Волна 4: Нить.
    ("client:stylist_error", {"reason": "timeout"}),
    ("client:stylist_shop_open", {"role": "fill"}),
    ("client:stylist_scope_view", None),
    ("client:stylist_look_reaction", {"reaction": "meh", "reason": "too_much_shop"}),
    ("client:stars_closest_tap", None),
    ("client:look_reaction", {"kind": "stylist", "reaction": "like", "surface": "stylist"}),
    ("client:mood_meh", {"reasons": "colors,items"}),
    ("client:mood_word_change", {"slot": 2, "own": True}),
    ("client:mood_shop_tap", None),
    ("client:style_explain_open", None),
    ("client:style_source_change", {"source": "hidden"}),
    ("client:style_feed_open", None),
    ("client:sign_feed_open", None),
    ("client:tryon_bg_start", {"surface": "stars", "funding": "free"}),
    ("client:tryon_photo_delete", None),
    # Волна 5: коллаж мудборда.
    ("client:mood_consent_shown", {"body_ready": True}),
    ("client:mood_consent", {"choice": "allow"}),
    ("client:mood_build_wait", None),
    ("client:mood_build_long", None),
    ("client:mood_result_view", {"face": False}),
    ("client:mood_rebuild", {"trigger": "meh", "reason": "not_me"}),
    ("client:mood_rebuild_blocked", {"why": "limit"}),
    ("client:mood_restore_prev", None),
    ("client:mood_share_open", {"kind": "mood", "face": True}),
    ("client:mood_report", {"reason": "someone_else"}),
    # Волна 6 (`24-wave6-spec.md` 2.7): экран доступа, оплата на Android, бот на iOS.
    ("client:access_screen_view", {"trigger": "wall", "platform": "android"}),
    ("client:access_cta_tap", {"trigger": "tryon_out", "product_key": "pro_30"}),
    ("client:bot_offer_tap", {"trigger": "ending"}),
]


def test_every_client_type_has_a_schema() -> None:
    """Security M-1 (волна 2): схема props есть у каждого типа allowlist'а, и ни у одного нет
    свободной строки — только перечисления, узкие шаблоны и числа в пределах."""
    assert set(analytics.CLIENT_PROP_SCHEMAS) == analytics.CLIENT_EVENT_ALLOWLIST
    assert set(analytics.CLIENT_TAP_PROPS) <= analytics.CLIENT_TAP_TARGETS
    assert analytics.CLIENT_CLOSED_TYPES <= set(analytics.CLIENT_PROP_SCHEMAS)
    for etype in analytics.CLIENT_CLOSED_TYPES:
        schema = analytics.CLIENT_PROP_SCHEMAS[etype]
        assert schema.required == frozenset(schema.keys), etype
    rules = [r for s in analytics.CLIENT_PROP_SCHEMAS.values() for r in s.keys.values()]
    rules += [r for extra in analytics.CLIENT_TAP_PROPS.values() for r in extra.values()]
    for rule in rules:
        if isinstance(rule, frozenset):
            assert all(len(v) <= analytics.ACTOR_PROPS_MAX_STR for v in rule)
        elif hasattr(rule, "pattern"):
            # Шаблон-«токен», не свободный текст: ни пробела, ни кириллицы.
            assert rule.fullmatch("Платье в горошек") is None and rule.fullmatch("a b") is None
        else:
            assert rule == "bool" or type(rule).__name__ in ("_Int", "_Num"), rule
    keys = {k for s in analytics.CLIENT_PROP_SCHEMAS.values() for k in s.keys}
    keys |= {k for extra in analytics.CLIENT_TAP_PROPS.values() for k in extra}
    for key in keys:
        assert not analytics.prop_key_forbidden(key), key
        assert analytics.actor_props_violation({key: 1}) is None, key
    # Всё, что шлёт мобилка, покрыто списком выше.
    assert {t for t, _ in MOBILE_PAYLOADS} == analytics.CLIENT_EVENT_ALLOWLIST


@pytest.mark.parametrize(("etype", "props"), MOBILE_PAYLOADS)
def test_mobile_payloads_pass_their_schema(etype: str, props: dict[str, Any] | None) -> None:
    assert analytics.check_client_props(etype, dict(props or {})) == (dict(props or {}), 0, None)


async def test_mobile_payloads_land_whole_in_person_rows(
    api: httpx.AsyncClient, sm: SM, keys_on: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Реальные props мобилки ложатся в строку человека целиком: ни дропа, ни вырезания. Плюс
    `dwell_ms` у смахивания Shop снимается до схемы (гейт 25.09), а не роняет событие."""
    uid = await _user(sm, "+79995583310")
    events = []
    for i, (etype, props) in enumerate(MOBILE_PAYLOADS):
        if etype == "client:shop_swipe_left":
            props = {"dwell_ms": 1200}
        events.append(
            _ev(
                2000 + i, etype, episode_id="episode-mob-001", **({"props": props} if props else {})
            )
        )
    with caplog.at_level(logging.WARNING, logger="swap.client"):
        for start in range(0, len(events), 50):
            await _batch(
                api, uid, "launch-v2-mob-001", events[start : start + 50], schema_version=2
            )
    assert "drop" not in caplog.text and "strip" not in caplog.text, caplog.text
    got = sorted(
        (r.event_type, json.dumps(r.props, sort_keys=True))
        for r in await _rows(sm, AnalyticsEvent.event_type.like("client:%"))
    )
    want = sorted(
        (
            etype,
            json.dumps(
                {
                    **({} if etype == "client:shop_swipe_left" else props or {}),
                    "platform": "android",
                },
                sort_keys=True,
            ),
        )
        for etype, props in MOBILE_PAYLOADS
    )
    assert got == want


@pytest.mark.parametrize("mode", ["keys_on", "keys_off"])
async def test_person_rows_strip_unknown_keys_and_drop_bad_values(
    api: httpx.AsyncClient,
    sm: SM,
    mode: str,
    request: pytest.FixtureRequest,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Строка с человеком: незнакомый ключ вырезается (счёт — в drop-логе батча), неверный тип
    или значение вне перечисления роняют событие, ПД-ключ роняет событие и тогда, когда схема его
    вырезала бы. Старый `shop_card_tap` принимается. Без ключей прежние типы — как до D-183."""
    request.getfixturevalue(mode)
    uid = await _user(sm, "+79995583320")
    events = [
        _ev(2100, "client:tap", props={"target": "tryon_open", "item_title": "x"}),
        _ev(2101, "client:shop_view", props={"position": "main", "source": "open", "a": 1, "b": 2}),
        _ev(2102, "client:tap", props={"target": "wardrobe_add_photo", "source": "scanner"}),
        _ev(2103, "client:session_end", props={"duration_sec": 10, "sw_shop": -1}),
        _ev(2104, "client:session_end", props={"duration_sec": "10"}),
        _ev(2105, "client:paywall", props={"wallet": "tryon", "event": "shown", "cassa": 1}),
        _ev(2106, "client:daily_seen", props={"state": "ready", "count": 2, "phone_hint": 1}),
        _ev(2107, "client:shop_card_tap", props={"source": "feed"}),
        _ev(2108, "client:push_opened", props={"event_type": "shop:unknown_kind"}),
        _ev(2109, "client:claim_stub", props={"event": "shown", "first": True, "mode": "full"}),
    ]
    with caplog.at_level(logging.WARNING, logger="swap.client"):
        await _batch(api, uid, f"launch-v2-strip-{mode}", events)
    rows = {r.event_type: r for r in await _rows(sm, AnalyticsEvent.event_type.like("client:%"))}
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("pd_key_in_props" in m for m in msgs) == 1
    assert rows["client:shop_card_tap"].props is not None
    assert rows["client:shop_card_tap"].props["source"] == "feed"
    if mode == "keys_off":
        # Прежние типы без ключей схемой не проверяются: всё, кроме ПД-ключа, как до D-183.
        assert set(rows) == {
            "client:tap",
            "client:shop_view",
            "client:session_end",
            "client:paywall",
            "client:shop_card_tap",
            "client:push_opened",
            "client:claim_stub",
        }
        assert not any("strip" in m for m in msgs)
        return
    assert set(rows) == {
        "client:tap",
        "client:shop_view",
        "client:shop_card_tap",
        "client:claim_stub",
    }
    stub = rows["client:claim_stub"].props
    assert stub == {"event": "shown", "first": True, "platform": "android"}
    assert rows["client:tap"].props == {"target": "tryon_open", "platform": "android"}
    assert rows["client:shop_view"].props == {
        "position": "main",
        "source": "open",
        "platform": "android",
    }
    assert sum("schema_bad_value" in m for m in msgs) == 5, msgs
    assert any("strip client:tap: unknown_prop_keys x1" in m for m in msgs), msgs
    assert any("strip client:shop_view: unknown_prop_keys x2" in m for m in msgs), msgs
    assert any("strip client:claim_stub: unknown_prop_keys x1" in m for m in msgs), msgs
    # В лог — только счёт, не имена вырезанных ключей.
    assert "item_title" not in caplog.text


# ── Волна 2: pre-auth выборка только по отметке экрана Code ─────────────────────────────────


async def test_preauth_lookup_runs_only_after_the_code_mark(
    api: httpx.AsyncClient, sm: SM, keys_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester 12.10, LOW: публичный канал, записав строку экрана Code, ставит в Valkey отметку
    по `launch_ref` запуска (TTL 30 минут); авторизованный батч без отметки в базу за pre-auth
    строками не ходит вовсе."""
    from redis.asyncio import Redis

    calls: list[list[str]] = []
    real = analytics_api._preauth_rows

    async def spy(session: AsyncSession, sids: list[str]) -> list[Any]:
        calls.append(sids)
        return await real(session, sids)

    monkeypatch.setattr(analytics_api, "_preauth_rows", spy)
    launch = "launch-v2-mark-001"
    key = f"analytics:precode:{analytics.launch_ref(launch)}"
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await _public(api, launch, ["Splash", "Phone"], 7000)
        assert not await client.exists(key)
        uid = await _user(sm, "+79995583330")
        for n in (2200, 2201):
            await _batch(api, uid, launch, [_ev(n, episode_id="episode-mark-1")], schema_version=2)
        assert calls == []  # ни одной выборки: экрана кода у запуска не было

        await _public(api, launch, ["Code"], 7100)
        ttl = await client.ttl(key)
        assert 0 < ttl <= 30 * 60
        await _batch(api, uid, launch, [_ev(2202, episode_id="episode-mark-1")], schema_version=2)
        assert len(calls) == 1
        pre = await _rows(
            sm, AnalyticsEvent.event_type.in_(analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST)
        )
        assert len(pre) == 5 and all(r.actor_id == analytics.actor_id_for(uid) for r in pre)
        # Связали — запуск закрыт, выборок больше нет, даже при живой отметке.
        await _batch(api, uid, launch, [_ev(2203, episode_id="episode-mark-1")], schema_version=2)
        assert len(calls) == 1
    finally:
        await client.aclose()


# ── Волна 2: платёжные события несут человека ───────────────────────────────────────────────


async def test_payment_events_carry_the_person(
    api: httpx.AsyncClient, sm: SM, keys_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Покупка пакета начата (`tryon_purchase_initiated`, ручка) и оплачена
    (`tryon_purchase_completed`, вебхук ЮKassa) — строки с человеком, как сделки и примерки:
    без сессии, props — канал и ключ пакета, без сумм и реквизитов."""
    from app.models.payment import Payment
    from app.services import billing_service

    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")
    monkeypatch.setattr(s, "billing_webhook_path_secret", "whsec-test-0123456789")

    async def fake_create(_s: Any, idem_key: str, _body: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": f"yk-{idem_key[:8]}",
            "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout/x"},
        }

    monkeypatch.setattr(billing_service, "_yk_create", fake_create)
    uid = await _user(sm, "+79995583340")
    r = await api.post(
        "/billing/payments", json={"product_key": "look_5", "channel": "app"}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text
    async with sm() as ss:
        payment = await ss.get(Payment, r.json()["payment_id"])
    assert payment is not None

    async def fake_fetch(_s: Any, yk_id: str, **_kw: Any) -> dict[str, Any]:
        rub = f"{payment.amount_rub}.00"
        return {"id": yk_id, "status": "succeeded", "amount": {"value": rub, "currency": "RUB"}}

    monkeypatch.setattr(billing_service, "_yk_fetch_payment", fake_fetch)
    hook = {"event": "payment.succeeded", "object": {"id": payment.yookassa_id}}
    r = await api.post("/billing/webhook/whsec-test-0123456789", json=hook)
    assert r.status_code == 200
    rows = await _rows(
        sm,
        AnalyticsEvent.event_type.in_(("tryon_purchase_initiated", "tryon_purchase_completed")),
    )
    assert sorted(r.event_type for r in rows) == [
        "tryon_purchase_completed",
        "tryon_purchase_initiated",
    ]
    for row in rows:
        assert row.actor_id == analytics.actor_id_for(uid) and row.actor_kv == analytics.ACTOR_KV
        assert row.session_id is None
        assert row.props == {"channel": "app", "product_key": "look_5"}
    assert {"tryon_purchase_initiated", "tryon_purchase_completed"} <= (
        analytics.SERVER_ACTOR_EVENTS
    )


# ── Волна 2: core_users_dump считает поля по человеку ───────────────────────────────────────


async def test_core_users_dump_fills_person_fields_with_keys(
    api: httpx.AsyncClient,
    sm: SM,
    keys_on: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """С ключом скрипт считает `actor_id` человека тем же кодом, что бэк, и заполняет поля из
    событий приложения; псевдоним в выгрузку не уходит. Без ключа — null и причина."""
    uid = await _user(sm, "+79995583350")
    async with sm() as s, s.begin():
        s.add(ShopInteraction(user_id=uid, outcome=ShopInteractionOutcome.HEART, lane="ADULT"))
    now = datetime.now(UTC)

    def at(sec: int) -> str:
        return (now - timedelta(minutes=30) + timedelta(seconds=sec)).isoformat()

    ep1, ep2, ep3 = "episode-core-001", "episode-core-002", "episode-core-003"
    plan: list[tuple[str, str, dict[str, Any] | None]] = [
        # Заход 1: начался с ленты Shop, ушёл в Kids.
        (ep1, "client:episode_start", {"cold": True}),
        (ep1, "client:shop_view", {"position": "main", "source": "open"}),
        (ep1, "client:product_open", {"source": "feed"}),
        (ep1, "client:product_open", {"source": "favorites"}),
        (ep1, "client:shop_card_tap", {"source": "store"}),
        (ep1, "client:feed_switch", {"from": "shop", "to": "kids", "via": "header"}),
        (ep1, "client:deck_end", {"feed": "kids"}),
        (ep1, "client:shop_filter_applied", {"categories": 1}),
        (ep1, "client:screen_view", {"screen": "ShopProduct"}),
        (ep1, "client:tap", {"target": "tryon_open"}),
        (ep1, "client:tryon_photo_picked", {"source": "camera", "subject": "product"}),
        (ep1, "client:tryon_viewed", None),
        (ep1, "client:session_end", {"duration_sec": 60}),
        # Заход 2: с Даром, чип Kids, конец колоды (новый бандл шлёт оба события).
        (ep2, "client:feed_opened", None),
        (ep2, "client:tap", {"target": "kids_chip", "on": True}),
        (ep2, "client:deck_exhausted", None),
        (ep2, "client:deck_end", {"feed": "free"}),
        (ep2, "client:feed_switch", {"from": "kids", "to": "free", "via": "chip"}),
        (ep2, "client:session_end", {"duration_sec": 180}),
        # Заход 3: только гардероб — лента не показана.
        (ep3, "client:wardrobe_home", {"state": "seed"}),
        (ep3, "client:tap", {"target": "daily_look_open"}),
        (ep3, "client:tap", {"target": "daily_add"}),
        (ep3, "client:screen_view", {"screen": "Wardrobe"}),
        (ep3, "client:screen_view", {"screen": "Wardrobe"}),
        (ep3, "client:look_tryon_result_viewed", {"partial": True}),
    ]
    events = [
        {
            "type": t,
            "client_event_id": f"evt-core-{i:06d}",
            "episode_id": ep,
            "at": at(i),
            **({"props": p} if p else {}),
        }
        for i, (ep, t, p) in enumerate(plan)
    ]
    await _batch(api, uid, "launch-v2-core-001", events, schema_version=2)
    # Старый бандл: конец колоды Даром без захода — считается в Даром.
    await _batch(api, uid, "launch-v2-core-002", [_ev(2300, "client:deck_exhausted")])

    url = sm.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MIN_DAYS", "1")
    monkeypatch.setenv("SHOW_IDS", "1")
    core = _load_script("core_users_dump")
    capsys.readouterr()
    assert await core.main() == 0
    raw = capsys.readouterr().out
    out = json.loads(raw)
    actor = analytics.actor_id_for(uid)
    assert actor and actor not in raw  # псевдоним наружу не уходит
    person = next(p for p in out["people"] if p.get("user_id") == uid)
    act, shop, darom = person["activity_30d"], person["shop"], person["darom"]
    assert act["sessions"] == 3
    assert (act["session_median_sec"], act["session_max_sec"]) == (120.0, 180.0)
    assert act["start_feed_share"] == {
        "shop": 0.5,
        "kids": 0.0,
        "free": 0.5,
        "known_episodes": 2,
        "unknown_episodes": 1,
    }
    assert shop["product_opens"] == {"feed": 1, "favorites": 1, "store": 1}
    assert shop["shop_filters"] == 1
    assert shop["kids_toggled"] == {"to_kids": 1, "from_kids": 1, "kids_chip": 1}
    assert darom["deck_end_count"] == {"shop": 0, "kids": 1, "free": 2}
    wd, tr = person["wardrobe"], person["tryon"]
    assert (wd["wardrobe_opens"], wd["daily_look_opened"], wd["daily_look_added"]) == (1, 1, 1)
    assert tr["tryon_opens"] == 1 and tr["tryon_viewed"] == 1 and tr["look_tryon_viewed"] == 1
    assert tr["tryon_photo_picked"] == {
        "n": 1,
        "source": {"camera": 1},
        "subject": {"product": 1},
    }
    assert person["top_screens"][0] == {"screen": "Wardrobe", "n": 2}
    meta = out["meta"]
    assert meta["actor_events"]["on"] is True and meta["actor_events"]["since"]
    # Строки с человеком появились сегодня — раньше в окне их нет, и это сказано словами.
    assert "до выката D-183" in meta["no_data"]["sessions"]
    assert "shop_search_text" in meta["no_data"]

    # Без ключа — как до D-183: null и причина.
    monkeypatch.setattr(get_settings(), "analytics_actor_key", "")
    assert await core.main() == 0
    off = json.loads(capsys.readouterr().out)
    person = next(p for p in off["people"] if p.get("user_id") == uid)
    assert person["activity_30d"]["sessions"] is None and person["top_screens"] is None
    assert off["meta"]["actor_events"]["on"] is False
    assert "без ANALYTICS_ACTOR_KEY" in off["meta"]["no_data"]["product_opens"]


async def test_nested_props_are_dropped_even_without_actor_keys(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HR5 2026-10-19 (data M-6, surface L-2): форма props проверяется при любом режиме. Без ключей
    D-183 вложенный объект раньше проходил, а денилист ПД смотрит только на верхний уровень —
    `{"x": {"phone": …}}` ложился в базу."""
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "")
    monkeypatch.setattr(s, "subid_key", "")
    uid = await _user(sm, "+79995583199")
    await _batch(
        api,
        uid,
        "launch-v2-nested-1",
        [_ev(990, props={"x": {"phone": "+79990000000"}}), _ev(991, props={"ok": "flat"})],
    )
    rows = await _rows(sm, AnalyticsEvent.event_type == "client:feed_opened")
    assert [r.props.get("ok") if r.props else None for r in rows] == ["flat"]


async def test_2_0_events_are_accepted_with_their_schema(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SWAP 2.0, волна 0 (§3.9): события клиента 2.0 заведены заранее — иначе сервер молча
    дропает незнакомый тип. Схема закрытая: значение вне перечисления роняет событие."""
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "")
    monkeypatch.setattr(s, "subid_key", "")
    uid = await _user(sm, "+79995583201")
    await _batch(
        api,
        uid,
        "launch-v2-new-accent",
        [
            _ev(
                995, "client:today_open", props={"open_count": 1, "cached": True, "source": "fresh"}
            ),
            _ev(
                996, "client:today_open", props={"open_count": 1, "cached": True, "source": "bogus"}
            ),
            _ev(
                997,
                "client:feed_view",
                props={"bucket": "05_12", "gesture": "scroll", "source": "feed"},
            ),
        ],
    )
    rows = await _rows(sm, AnalyticsEvent.event_type.in_(("client:today_open", "client:feed_view")))
    assert sorted(r.event_type for r in rows) == ["client:feed_view", "client:today_open"]
