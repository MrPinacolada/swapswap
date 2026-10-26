"""D-60 в фазе B (D-0.49, юрист §5 п.4 в 21-feed-personalisation): `subid` и `user_id` не
встречаются ни в одной строке, ни в одном логе.

Фаза B впервые кладёт `user_id` рядом с уходом в магазин — в ОТДЕЛЬНУЮ таблицу намерений. Это
ровно то место, где партнёрская цепочка (`subid` в ссылке → `shop_out_clicks` → кабинет сети)
могла бы стать обратимой до человека, если бы кто-то «для удобства» добавил колонку, аргумент
или строку лога. Тесты ниже — замок на пять дверей:

1. у `ShopOutIntent` нет атрибута `subid`, у `ShopOutClick` нет `user_id`;
2. событие `shop_out` не несёт `user_id` ни в props, ни в `session_id`;
3. сигнатура `shop_service.out()` не принимает пользователя (и `record_out_intent` — subid);
4. ни один вызов логгера в `shop_service.py` и `api/shop.py` не форматирует `user` рядом с
   `subid` — проверяется по AST исходника, как source-read тесты в мобилке;
5. (security 24.09, M-1) строки нельзя сджойнить и по ОБЩИМ ЗНАЧЕНИЯМ: первые четыре замка
   смотрели только на колонки, а клик и намерение совпадали по `product_id` и `now()` одной
   транзакции — `JOIN … ON product_id AND created_at` возвращал пару subid → человек.
"""

from __future__ import annotations

import ast
import inspect
from types import ModuleType

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import shop as shop_api
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopOutClick, ShopProduct, ShopStore
from app.models.shop_out_intent import ShopOutIntent, product_token
from app.models.user import User
from app.services import analytics, shop_service

SM = async_sessionmaker[AsyncSession]


# ── 1. Таблицы ───────────────────────────────────────────────────────────────────────────────


def test_intent_has_no_subid_and_click_has_no_user_id() -> None:
    """Две таблицы про уход — и у каждой ровно одна из двух половин ключа к человеку."""
    assert "subid" not in ShopOutIntent.__table__.columns
    assert not hasattr(ShopOutIntent, "subid")
    assert "user_id" in ShopOutIntent.__table__.columns

    assert "user_id" not in ShopOutClick.__table__.columns
    assert not hasattr(ShopOutClick, "user_id")
    assert "subid" in ShopOutClick.__table__.columns
    # И FK на `users` у журнала уходов нет вовсе — не только колонки с таким именем.
    assert all(fk.column.table.name != "users" for fk in ShopOutClick.__table__.foreign_keys)


# ── 3. Сигнатуры ─────────────────────────────────────────────────────────────────────────────


def test_out_signature_takes_no_user_and_intent_takes_no_subid() -> None:
    out_params = inspect.signature(shop_service.out).parameters
    assert "subid" in out_params
    assert not any("user" in name.lower() for name in out_params), list(out_params)

    intent_params = inspect.signature(shop_service.record_out_intent).parameters
    assert "user_id" in intent_params
    # `session` здесь — сессия БД; запрещены псевдоним сессии и всё, что на него похоже.
    assert not any(
        "subid" in name.lower() or name.lower() in {"session_id", "session_hash"}
        for name in intent_params
    ), list(intent_params)


# ── 4. Логи ──────────────────────────────────────────────────────────────────────────────────

_LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}


def _logger_calls(module: ModuleType) -> list[str]:
    """Исходник каждого вызова `_log.<method>(...)` в модуле — по AST, а не по строкам: вызов
    логгера может занимать несколько строк, и построчный grep пропустил бы `subid` на одной и
    `user_id` на следующей."""
    src = inspect.getsource(module)
    tree = ast.parse(src)
    calls: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _LOG_METHODS
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id.endswith("log")
        ):
            calls.append(ast.get_source_segment(src, node) or "")
    return calls


@pytest.mark.parametrize("module", [shop_service, shop_api], ids=["shop_service", "api_shop"])
def test_no_log_call_formats_user_next_to_subid(module: ModuleType) -> None:
    calls = _logger_calls(module)
    assert calls, "в модуле нет ни одного вызова логгера — проверять нечего, тест устарел"
    for call in calls:
        low = call.lower()
        assert not ("subid" in low and "user" in low), f"user и subid в одном логе:\n{call}"


# ── 2. Событие `shop_out` ────────────────────────────────────────────────────────────────────


async def _seed(sm: SM) -> tuple[int, int]:
    """Один пользователь, один выпущенный магазин, один товар. Возвращает (user_id, product_id)."""
    async with sm() as s, s.begin():
        u = User(phone="+79995560001", name="Аня")
        s.add(Category(key="DRESSES", name="Платья", group_key="DRESSES"))
        store = ShopStore(
            connector_key="admitad_d60",
            network=ShopNetwork.ADMITAD,
            external_id="60",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add_all([u, store])
        await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key="d60",
            title="Платье",
            category_key="DRESSES",
            price=2990,
            pictures=["https://cdn.example/d60.jpg"],
            out_url="https://ad.example/g/d60/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        s.add(p)
        await s.flush()
        return u.id, p.id


async def test_shop_out_click_carries_the_session_hash_not_the_user(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Реальный уход через API: журнал уходов держит партнёрскую метку (без `SUBID_KEY` — хэш
    сессии от bearer-токена), намерение — `user_id`; ни одна строка не держит и то и другое.
    D-183: события `shop_out` в потоке аналитики больше нет вовсе."""
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    uid, pid = await _seed(sm)
    token = create_access_token(uid)
    subid = analytics.session_hash(token)
    assert subid and len(subid) == 16

    r = await api.post(f"/shop/products/{pid}/out", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert r.json()["url"].endswith(f"subid={subid}")

    async with sm() as s:
        events = list(
            await s.scalars(select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_out"))
        )
        clicks = list(await s.scalars(select(ShopOutClick)))
        intents = list(await s.scalars(select(ShopOutIntent)))

    assert events == [] and len(clicks) == 1 and len(intents) == 1
    click, intent = clicks[0], intents[0]

    assert click.subid == subid
    assert intent.user_id == uid
    # Намерение и клик нельзя склеить по общему ключу: у намерения нет subid, у клика — user_id.
    assert {"subid", "user_id"} & set(ShopOutIntent.__table__.columns.keys()) == {"user_id"}
    assert {"subid", "user_id"} & set(ShopOutClick.__table__.columns.keys()) == {"subid"}


# ── 5. Корреляция по значениям (security 24.09, M-1) ─────────────────────────────────────────


def test_intent_keeps_no_product_id() -> None:
    """Товар в открытом виде — половина джойна с журналом уходов; у намерения его нет."""
    cols = set(ShopOutIntent.__table__.columns.keys())
    assert "product_id" not in cols
    assert "product_token" in cols
    assert all(
        fk.column.table.name != "shop_products" for fk in ShopOutIntent.__table__.foreign_keys
    )


def test_product_token_is_keyed_per_person_and_hides_the_product() -> None:
    """Токен стабилен для пары (человек, товар) — на этом держится склейка лесенки, — но у двух
    людей на одном товаре разный, и без секрета из id товара его не получить."""
    secret = get_settings().jwt_secret
    a1 = product_token(secret, user_id=1, product_id=42)
    assert a1 == product_token(secret, user_id=1, product_id=42)
    assert a1 != product_token(secret, user_id=2, product_id=42)
    assert a1 != product_token(secret, user_id=1, product_id=43)
    assert a1 != product_token(secret + "x", user_id=1, product_id=42)
    assert "42" not in a1 and len(a1) == 32


async def test_click_and_intent_do_not_join_on_time_or_product(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Реальный уход через API. Ровно тот джойн, которым ревью восстановило пару, обязан вернуть
    пусто; время намерения — сутки, а не момент клика; транзакции у строк разные (иначе общий
    `now()` и общий `xmin` снова стали бы ключом)."""
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    uid, pid = await _seed(sm)
    r = await api.post(
        f"/shop/products/{pid}/out", headers={"Authorization": f"Bearer {create_access_token(uid)}"}
    )
    assert r.status_code == 200, r.text

    async with sm() as s:
        click = (await s.scalars(select(ShopOutClick))).one()
        intent = (await s.scalars(select(ShopOutIntent))).one()
        # Джойн из отчёта ревью, переписанный на то, что осталось: у намерения нет товара, и
        # по времени строки тоже не совпадают.
        pairs = (
            await s.execute(
                text(
                    "SELECT c.subid, i.user_id FROM shop_out_clicks c "
                    "JOIN shop_out_intents i ON i.created_at = c.created_at"
                )
            )
        ).all()
        xmins = (
            await s.execute(
                text(
                    "SELECT (SELECT xmin::text FROM shop_out_clicks), "
                    "(SELECT xmin::text FROM shop_out_intents)"
                )
            )
        ).one()

    assert pairs == []
    assert intent.created_at != click.created_at
    ts = intent.created_at
    assert (ts.hour, ts.minute, ts.second, ts.microsecond) == (0, 0, 0, 0), ts
    assert ts.date() == click.created_at.astimezone(ts.tzinfo).date()
    assert intent.product_token == product_token(
        get_settings().jwt_secret, user_id=uid, product_id=pid
    )
    assert intent.product_token != str(pid)
    assert xmins[0] != xmins[1], "клик и намерение записаны одной транзакцией"


# ── 6. Гейт 25.09: общие значения за пределами двух таблиц ───────────────────────────────────


async def test_skip_dwell_never_reaches_the_pseudonymous_stream(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-LOG кладёт `dwell_ms` скипа в `shop_interactions` рядом с `user_id`. Если то же целое
    лежит в событии с `session_id` (= `subid`), `JOIN … ON dwell_ms` даёт пару subid → человек.
    Клиент старой линии поле ещё шлёт — ingest обязан его срезать."""
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    uid, pid = await _seed(sm)
    token = create_access_token(uid)
    headers = {"Authorization": f"Bearer {token}"}
    dwell = 3457

    r = await api.post(f"/shop/products/{pid}/skip", headers=headers, json={"dwell_ms": dwell})
    assert r.status_code == 204, r.text
    r = await api.post(
        "/analytics/batch",
        headers=headers,
        json={
            "launch_id": "launch-d60-dwell",
            "events": [
                {
                    "type": "client:shop_swipe_left",
                    "client_event_id": "evt-d60-dwell-0001",
                    "props": {"dwell_ms": dwell},
                }
            ],
        },
    )
    assert r.status_code == 204, r.text

    async with sm() as s:
        journal = (await s.execute(text("SELECT user_id, dwell_ms FROM shop_interactions"))).all()
        events = list(
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "client:shop_swipe_left")
            )
        )
        joined = (
            await s.execute(
                text(
                    "SELECT ae.session_id, si.user_id FROM shop_interactions si "
                    "JOIN analytics_events ae ON ae.session_id IS NOT NULL "
                    "AND EXISTS (SELECT 1 FROM jsonb_each_text(ae.props::jsonb) kv "
                    "WHERE kv.value = si.dwell_ms::text)"
                )
            )
        ).all()

    assert journal == [(uid, dwell)]  # журнал решений dwell держит — это его цель
    assert len(events) == 1 and events[0].session_id == analytics.session_hash(token)
    assert "dwell_ms" not in (events[0].props or {}), events[0].props
    assert joined == []


async def test_out_rate_limit_keeps_no_action_times(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Скользящее окно писало ZSET со временем каждого ухода под ключом с `user_id` — рядом с
    `shop_out_clicks.created_at` это пара subid → человек. Фиксированное окно хранит только
    счётчик, а срок жизни ключа — граница окна по сетке, не момент ухода."""
    from redis.asyncio import Redis

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    uid, pid = await _seed(sm)
    r = await api.post(
        f"/shop/products/{pid}/out", headers={"Authorization": f"Bearer {create_access_token(uid)}"}
    )
    assert r.status_code == 200, r.text

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        keys = sorted([k async for k in redis.scan_iter(f"rl:shop:out:*{uid}*")])
        seen = {
            k: (await redis.type(k), await redis.get(k), await redis.expiretime(k)) for k in keys
        }
    finally:
        await redis.aclose()

    assert len(seen) == 2, seen  # минута и сутки
    for key, (kind, value, expires_at) in seen.items():
        window = 60 if ":min:" in key else 86_400
        bucket = int(key.rsplit(":", 1)[1])
        assert kind == "string" and value == "1", (key, kind, value)
        assert expires_at == (bucket + 1) * window, (key, expires_at)


async def test_fixed_window_counts_exactly_and_leaks_no_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`enforce_fixed`: пачка пропускает ровно `limit`, Retry-After — до границы окна, в Valkey
    только счётчик. То же окно у `rl:analytics:{uid}` (батчи аналитики несут `session_id`)."""
    import time

    from redis.asyncio import Redis

    from app.core import ratelimit

    # Середина текущего минутного окна: стык окон тест не ловит, а граница окна (EXPIREAT) ещё
    # впереди по часам Valkey.
    now = (int(time.time()) // 60) * 60 + 30.25
    monkeypatch.setattr(ratelimit, "_clock", lambda: now)
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        w = ratelimit.Window("rl:analytics:4242", 3, 60)
        for _ in range(3):
            await ratelimit.enforce_fixed(redis, [w])
        with pytest.raises(ratelimit.RateLimited) as hit:
            await ratelimit.enforce_fixed(redis, [w])
        bucket = int(now // 60)
        key = f"rl:analytics:4242:{bucket}"
        assert await redis.type(key) == "string"
        assert await redis.get(key) == "4"
        assert await redis.expiretime(key) == (bucket + 1) * 60
        assert await redis.exists("rl:analytics:4242") == 0
    finally:
        await redis.aclose()
    assert hit.value.retry_after == int((bucket + 1) * 60 - now) + 1


async def test_intent_never_records_the_surface(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security 26.10 (M-1): поверхность ухода в намерение не пишется — редкий вход за сутки
    сводил клик с человеком по «день · магазин · категория · вход»."""
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    uid, pid = await _seed(sm)
    r = await api.post(
        f"/shop/products/{pid}/out",
        headers={"Authorization": f"Bearer {create_access_token(uid)}"},
        json={"entry": "push_saved"},
    )
    assert r.status_code == 200, r.text
    async with sm() as s:
        intent = (await s.scalars(select(ShopOutIntent))).one()
    assert intent.surface is None
