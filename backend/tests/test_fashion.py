"""Мода в образе дня (спека tg-autopost §17.10, D-181).

Чистые функции (доля внутри категории, сравнение с прошлым годом, сглаживание, итог и класс
при пропавшем источнике), выбор блока `trends` (выключатели, каталог, лимиты), проверка
`accents`, payload стилиста, клиенты Wordstat и DataForSEO на подставном транспорте (429, ошибка
= нет сигнала, ключи не в логах), сбор и сборка недели, добор в пул, API страницы «Мода».
Платных вызовов нет: сеть подменена `httpx.MockTransport`, ключи подставные.
"""

from __future__ import annotations

import base64
import json
import logging
import math
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.autopost import AutopostPost
from app.models.enums import (
    AdminAuditAction,
    LookSlot,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.fashion import (
    FashionGuide,
    FashionPhrase,
    FashionSignalPoint,
    FashionSourceRun,
    FashionTrend,
)
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.services.autopost import placeholders, stylist
from app.services.autopost import service as autopost_service
from app.services.category_service import seed_categories
from app.services.fashion import clients, collect, trends, vocab
from app.services.fashion import seed as fashion_seed
from app.services.fashion import service as fashion
from app.services.weather_score import Conditions
from app.shop.registry import CONNECTORS

SM = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 10, 11, 22, 39, tzinfo=UTC)  # пн 12.10 01:39 МСК — ночь сбора
WEEK = date(2026, 10, 12)
LAST = date(2026, 10, 5)
WS_KEY = "ws-secret-key-123"
DFS_PASS = "dfs-secret-pass-456"


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _weeks(end: date, n: int, value: Callable[[int], float]) -> dict[date, float]:
    """`n` недель до `end` включительно; `value(i)` — i недель назад."""
    return {end - timedelta(weeks=i): value(i) for i in range(n)}


# ── чистые функции ────────────────────────────────────────────────────────────────────────────


def test_weeks_and_iso_label() -> None:
    assert fashion.current_week(NOW) == WEEK and fashion.last_full_week(NOW) == LAST
    assert trends.iso_week(WEEK) == "2026-W42"


def test_share_inside_category_removes_category_season() -> None:
    """Категория выросла вдвое (сезон), доля фразы в ней та же — роста нет."""
    base = _weeks(LAST, 60, lambda i: 2000.0 if i < 8 else 1000.0)
    phrase = _weeks(LAST, 60, lambda i: 400.0 if i < 8 else 200.0)
    a = trends.share_series(phrase, base)
    assert a[LAST] == pytest.approx(401 / 2001)
    sig = trends.phrase_signal(phrase, base, LAST, shrink_k=300)
    assert sig is not None and abs(sig.z) < 0.01 and trends.classify(sig.z) == "flat"


def test_yoy_rising_and_falling() -> None:
    base = _weeks(LAST, 60, lambda i: 1000.0)
    rising = _weeks(LAST, 60, lambda i: 400.0 if i < 8 else 100.0)
    sig = trends.phrase_signal(rising, base, LAST, shrink_k=300)
    assert sig is not None and sig.yoy == pytest.approx(401 / 101, rel=1e-6)
    # z = log(yoy), прижатый объёмом: 1600 за 4 недели при K=300.
    assert sig.z == pytest.approx(math.log(401 / 101) * 1600 / 1900, rel=1e-6)
    assert trends.classify(sig.z) == "up"
    falling = _weeks(LAST, 60, lambda i: 50.0 if i < 8 else 400.0)
    sig2 = trends.phrase_signal(falling, base, LAST, shrink_k=300)
    assert sig2 is not None and trends.classify(sig2.z) == "down"


def test_no_year_ago_means_no_signal() -> None:
    short = _weeks(LAST, 10, lambda i: 100.0)
    assert trends.phrase_signal(short, None, LAST, shrink_k=300) is None


def test_small_volume_is_shrunk_to_zero() -> None:
    tiny = _weeks(LAST, 60, lambda i: 3.0 if i < 8 else 0.0)
    sig = trends.phrase_signal(tiny, None, LAST, shrink_k=300)
    assert sig is not None and sig.yoy == pytest.approx(4.0)
    assert trends.classify(sig.z) == "flat"  # рост вчетверо, но 12 запросов за месяц


def test_rise_without_momentum_is_capped() -> None:
    """Год к году выросло, но последние 4 недели ниже предыдущих — не «растёт»."""
    s = _weeks(LAST, 60, lambda i: 300.0 if i < 4 else (900.0 if i < 8 else 100.0))
    sig = trends.phrase_signal(s, None, LAST, shrink_k=0.0001)
    assert sig is not None and sig.mom is not None and sig.mom < 1
    assert sig.z <= trends.CLASS_THRESHOLD and trends.classify(sig.z) == "flat"


def test_combine_redistributes_missing_weights() -> None:
    full = trends.combine({"ru": 1.0, "global": 0.0, "audience": 0.0, "supply": 0.0})
    assert full == pytest.approx(0.55)
    # Нет глобального: 0,55 / 0,75 у ru.
    assert trends.combine({"ru": 1.0, "audience": 0.0, "supply": 0.0}) == pytest.approx(0.55 / 0.75)
    assert trends.combine({"audience": 0.5}) == pytest.approx(0.5)
    assert trends.combine({"ru": None, "global": None}) is None


def test_audience_and_supply_smoothing() -> None:
    # Нет решений по значению — сглаживание тянет к общей доле: лифт 1.
    assert trends.audience_z(0, 0, 100, 1000) == pytest.approx(0.0)
    up = trends.audience_z(40, 100, 100, 1000)
    assert up is not None and up > 0
    assert trends.audience_z(1, 1, 0, 0) is None
    assert trends.audience_signal(0.5, 0.9) == trends.CLASS_THRESHOLD  # 7 дней хуже 28
    assert trends.audience_signal(0.5, 0.2) == 0.5
    assert trends.supply_z(10, 20, 10, 100) is not None
    assert trends.supply_z(10, 20, 10, 100) > 0  # type: ignore[operator]
    assert trends.supply_z(0, 0, 10, 100) is None and trends.supply_z(1, 5, 0, 100) is None


def _vt(axis: str, value: str, score: float | None, **kw: Any) -> trends.ValueTrend:
    kw.setdefault("catalog", {"TOPS_SWEATERS": 3})
    return trends.ValueTrend(axis=axis, value=value, z={"ru": score}, score=score, **kw)


def test_select_overrides_catalog_and_limits() -> None:
    values = [_vt("color", c, 0.3 + i / 10) for i, c in enumerate(vocab.VALUES["color"][:8])]
    values += [
        _vt("print", "FLORAL", 0.9, catalog={}),  # растёт, но в каталоге нет
        _vt("fit", "OVERSIZE", -0.9),
        _vt("fit", "SLIM", -0.5),
        _vt("length", "MIDI", -0.4),
        _vt("length", "MAXI", -0.3),
        _vt("style", "CLASSIC", 0.0),
        _vt("style", "BOLD", None),
    ]
    sel = trends.select(values, {})
    assert len(sel.in_) == trends.MAX_IN and len(sel.out) == trends.MAX_OUT
    assert ("print", "FLORAL") not in {(v.axis, v.value) for v in sel.in_}
    assert [v.value for v in sel.out] == ["OVERSIZE", "SLIM", "MIDI"]
    top = sel.in_[0]
    overrides = {
        (top.axis, top.value): trends.MODE_OFF,
        ("style", "CLASSIC"): trends.MODE_ON,
        ("fit", "OVERSIZE"): trends.MODE_OFF,
    }
    sel2 = trends.select(values, overrides)
    keys = [(v.axis, v.value) for v in sel2.in_]
    assert keys[0] == ("style", "CLASSIC") and (top.axis, top.value) not in keys
    assert sel2.weights[("style", "CLASSIC")] == trends.FORCED_MIN_WEIGHT
    assert "OVERSIZE" not in [v.value for v in sel2.out]
    # Погода: в каталоге только свитеры, а сегодня свитерам нельзя — в `in` никого.
    assert trends.select(values, {}, season=lambda c: c != "TOPS_SWEATERS").in_ == []


def test_block_shape_and_in_pairs() -> None:
    sel = trends.select(
        [
            _vt("color", "RED", 1.7, categories=["BOTTOMS_SKIRTS"], catalog={"BOTTOMS_SKIRTS": 2}),
            _vt("fit", "OVERSIZE", -0.6),
        ],
        {},
    )
    block = trends.block("2026-W42", sel)
    assert block == {
        "version": "2026-W42",
        "apply": "soft",
        "max_accents_per_look": 2,
        "in": [{"axis": "color", "value": "red", "weight": 1.0, "categories": ["Юбки"]}],
        "out": [{"axis": "fit", "value": "oversize", "weight": 0.6}],
    }
    assert trends.in_pairs(block) == frozenset({("color", "RED")})
    assert fashion.in_entries(block) == [("color", "RED", ["BOTTOMS_SKIRTS"])]
    assert trends.block("x", trends.Selection([], [], {})) is None


def test_catalog_respects_trend_categories() -> None:
    v = _vt("color", "RED", 0.9, categories=["BOTTOMS_SKIRTS"], catalog={"TOPS_SWEATERS": 5})
    assert v.catalog_count() == 0 and trends.select([v], {}).in_ == []


# ── словарь ───────────────────────────────────────────────────────────────────────────────────


def test_seed_dictionary_is_valid() -> None:
    rows = fashion_seed.phrases_v1()
    assert 140 <= len(rows) <= 200
    phrases = [r["phrase_ru"] for r in rows]
    assert len(set(phrases)) == len(phrases)
    for r in rows:
        assert vocab.valid(str(r["axis"]), str(r["value"])), r
        assert r["category_key"] is None or r["category_key"] in vocab.CATEGORY_NAMES
        glob = r["phrases_global"]
        assert isinstance(glob, dict) and set(glob) == {"GB", "DE", "FR", "IT", "ES"}
        if r["baseline_ru"]:
            assert r["baseline_ru"] in vocab.GLOBAL_BASELINES, r["baseline_ru"]
        text = str(r["phrase_ru"])
        assert text == text.lower() and "ё" not in text
    assert {r["axis"] for r in rows} == set(vocab.AXES)
    # Значения словаря — коды наших осей, без MULTI у цвета.
    assert "MULTI" not in vocab.VALUES["color"] and "MIDI" in vocab.VALUES["length"]


def test_look_groups_match_autopost() -> None:
    assert fashion.LOOK_GROUPS == autopost_service.LOOK_GROUPS


def test_dataforseo_jobs_chunk_base_plus_four() -> None:
    rows = [FashionPhrase(**r) for r in fashion_seed.phrases_v1()]
    jobs = collect.dataforseo_jobs(rows, ["GB"])
    for _id, country, base, words in jobs:
        assert country == "GB" and len(words) + (1 if base else 0) <= 5
    skirts = [j for j in jobs if j[0].startswith("GB:юбка:")]
    assert skirts and all(j[2] == "skirt" and len(j[3]) <= 4 for j in skirts)
    styles = [j for j in jobs if j[0].startswith("GB::")]
    assert styles and all(j[2] is None and len(j[3]) <= 5 for j in styles)
    ws = collect.wordstat_jobs(rows)
    assert ("225", "юбка") in ws and ("43", "юбка миди") in ws
    assert len(ws) == len(set(ws))


# ── стилист ───────────────────────────────────────────────────────────────────────────────────


def _sp(pid: int, store: int, cat: str) -> ShopProduct:
    return ShopProduct(id=pid, store_id=store, category_key=cat, title="Вещь", attrs={})


def test_filter_accents() -> None:
    members = [(LookSlot.TOP, _sp(1, 10, "TOPS_SWEATERS")), (LookSlot.BOTTOM, _sp(2, 20, "X"))]
    feats = {
        1: ShopProductFeatures(
            product_id=1, store_id=10, source="sonnet", color_primary="RED", style_tags=["CASUAL"]
        ),
        2: ShopProductFeatures(product_id=2, store_id=20, text_length="MIDI"),
    }
    trends_in = frozenset({("color", "RED"), ("length", "MIDI"), ("style", "CASUAL")})
    raw = [
        {"axis": "color", "value": "red"},
        "мусор",
        {"axis": "print", "value": "floral"},  # не в тренде
        {"axis": "color", "value": "RED"},  # дубль
        {"axis": "length", "value": " midi "},
        {"axis": "style", "value": "casual"},  # третий — сверх лимита
    ]
    got = stylist.filter_accents(raw, trends_in=trends_in, members=members, features=feats)
    assert got == (("color", "RED"), ("length", "MIDI"))
    # В тренде, но не у выбранных вещей — отброшено.
    assert (
        stylist.filter_accents(
            [{"axis": "length", "value": "maxi"}],
            trends_in=frozenset({("length", "MAXI")}),
            members=members,
            features=feats,
        )
        == ()
    )
    assert stylist.filter_accents(raw, trends_in=frozenset(), members=members, features=feats) == ()
    assert stylist.filter_accents("нет", trends_in=trends_in, members=members, features=feats) == ()


def test_stylist_payload_new_fields_and_trends() -> None:
    prod = ShopProduct(id=1, store_id=10, category_key="TOPS_SWEATERS", title="Свитер", attrs={})
    feat = ShopProductFeatures(
        product_id=1,
        store_id=10,
        fit="OVERSIZE",
        style_tags=["CASUAL", "MINIMAL"],
        material_look="KNIT",
        warmth="WARM",
    )
    cand = stylist.candidate(prod, "TOPS", store_group=1, feat=feat, drop=())
    assert cand is not None
    item = cand.payload()
    assert item["fit"] == "oversize" and item["style_tags"] == ["casual", "minimal"]
    assert item["material_look"] == "knit" and item["warmth"] == "warm"
    bare = stylist.candidate(prod, "TOPS", store_group=1, feat=None, drop=())
    assert bare is not None
    assert not {"fit", "style_tags", "material_look", "warmth"} & set(bare.payload())
    weather = stylist.Weather(
        day=date(2026, 10, 12), feels_like={}, word=None, rain=False, snow=False
    )
    block = {"version": "2026-W42", "in": [{"axis": "color", "value": "red", "weight": 0.5}]}
    payload = stylist.build_payload(
        [cand], weather, n=3, trends=block, recent_accents=[{"axis": "color", "value": "red"}]
    )
    assert payload["trends"] == block
    assert payload["recent_accents"] == [{"axis": "color", "value": "red"}]
    assert "trends" not in stylist.build_payload([cand], weather, n=3)


def test_system_prompt_handbook_and_guide() -> None:
    plain = stylist.system_prompt(None)
    assert plain.startswith(stylist.SYSTEM_PROMPT) and stylist.HANDBOOK in plain
    assert "Сезонный гайд" not in plain
    with_guide = stylist.system_prompt("Бордовый — главный цвет")
    assert "Бордовый - главный цвет" in with_guide
    for text in (plain, with_guide, stylist.HANDBOOK):
        assert placeholders.EM_DASH not in text
    for word in placeholders.BANNED_WORDS:
        assert word not in stylist.HANDBOOK.lower(), word
    assert "trends.in" in stylist.HANDBOOK and "recent_accents" in stylist.HANDBOOK
    body = stylist.build_request("m", {}, max_tokens=100, guide="  ")
    assert body["system"] == plain
    accents = stylist.TOOL["input_schema"]["properties"]["accents"]
    assert accents["items"]["properties"]["axis"]["enum"] == list(vocab.AXES)
    assert accents["items"]["additionalProperties"] is False


def test_outcome_as_data_accents_only_with_trends() -> None:
    assert "accents" not in stylist.StylistOutcome("m", True).as_data()
    data = stylist.StylistOutcome("m", True, accents=(("color", "RED"),)).as_data()
    assert data["accents"] == [{"axis": "color", "value": "RED"}]
    assert stylist.StylistOutcome("m", True, accents=()).as_data()["accents"] == []


# ── клиенты на подставном транспорте ──────────────────────────────────────────────────────────


def _keys_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "fashion_trends_enabled", True)
    monkeypatch.setattr(s, "yandex_wordstat_api_key", WS_KEY)
    monkeypatch.setattr(s, "yandex_cloud_folder_id", "folder1")
    monkeypatch.setattr(s, "dataforseo_login", "login1")
    monkeypatch.setattr(s, "dataforseo_password", DFS_PASS)
    monkeypatch.setattr(s, "fashion_global_countries", "GB")

    async def _no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(clients, "sleep", _no_sleep)


def _mock(
    monkeypatch: pytest.MonkeyPatch, attr: str, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)

    monkeypatch.setattr(
        clients,
        attr,
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


def _ws_reply(value: Callable[[int], float], weeks: int = 104) -> httpx.Response:
    rows = [
        {
            "date": f"{(LAST - timedelta(weeks=i)).isoformat()}T00:00:00Z",
            "count": str(int(value(i))),  # Wordstat отдаёт число строкой
            "share": 0.0001,
        }
        for i in range(weeks)
    ]
    return httpx.Response(200, json={"results": rows})


async def test_wordstat_request_shape_and_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    _keys_on(monkeypatch)
    seen = _mock(monkeypatch, "wordstat_client_factory", lambda r: _ws_reply(lambda i: 10 + i))
    got = await clients.wordstat_dynamics(
        get_settings(), "юбка миди", "213", LAST - timedelta(weeks=104), LAST
    )
    (req,) = seen
    assert str(req.url) == clients.WORDSTAT_URL
    assert req.headers["authorization"] == f"Api-Key {WS_KEY}"
    body = json.loads(req.content)
    assert body["period"] == "PERIOD_WEEKLY" and body["regions"] == ["213"]
    assert body["folderId"] == "folder1" and body["phrase"] == "юбка миди"
    assert body["toDate"] == "2026-10-11T00:00:00Z"  # конец периода — воскресенье
    assert body["fromDate"].endswith("T00:00:00Z")
    assert date.fromisoformat(body["fromDate"][:10]).weekday() == 0
    assert got[LAST] == 10.0 and got[LAST - timedelta(weeks=3)] == 13.0


@pytest.mark.parametrize(
    ("status", "exc"),
    [(429, clients.RateLimited), (403, clients.AuthFailed), (500, clients.SourceError)],
)
async def test_wordstat_errors(
    monkeypatch: pytest.MonkeyPatch, status: int, exc: type[Exception]
) -> None:
    _keys_on(monkeypatch)
    _mock(monkeypatch, "wordstat_client_factory", lambda r: httpx.Response(status, text=WS_KEY))
    with pytest.raises(exc) as info:
        await clients.wordstat_dynamics(get_settings(), "юбка", "225", LAST, LAST)
    assert WS_KEY not in str(info.value)


def _dfs_reply(keywords: list[str], value: Callable[[str, int], float]) -> httpx.Response:
    data = [
        {
            # Неделя Google — с воскресенья.
            "date_from": (LAST - timedelta(weeks=i, days=1)).isoformat(),
            "date_to": (LAST - timedelta(weeks=i) + timedelta(days=5)).isoformat(),
            "values": [value(k, i) for k in keywords],
        }
        for i in range(104)
    ]
    return httpx.Response(
        200,
        json={
            "status_code": 20000,
            "tasks": [
                {
                    "status_code": 20000,
                    "result": [
                        {
                            "keywords": keywords,
                            "items": [
                                {"type": "google_trends_graph", "keywords": keywords, "data": data}
                            ],
                        }
                    ],
                }
            ],
        },
    )


async def test_dataforseo_request_shape_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _keys_on(monkeypatch)

    def handler(req: httpx.Request) -> httpx.Response:
        kws = json.loads(req.content)[0]["keywords"]
        return _dfs_reply(kws, lambda k, i: 50.0 if k == "skirt" else 5.0)

    seen = _mock(monkeypatch, "dataforseo_client_factory", handler)
    got = await clients.dataforseo_explore(
        get_settings(), ["skirt", "midi skirt"], 2826, LAST - timedelta(weeks=104), LAST
    )
    (req,) = seen
    assert str(req.url) == clients.DATAFORSEO_URL
    expected = base64.b64encode(f"login1:{DFS_PASS}".encode()).decode()
    assert req.headers["authorization"] == f"Basic {expected}"
    body = json.loads(req.content)
    assert body[0]["location_code"] == 2826 and body[0]["type"] == "web"
    assert got["skirt"][LAST] == 50.0 and got["midi skirt"][LAST] == 5.0
    # Ошибка задачи и блокировка — коды, без ключа.
    _mock(
        monkeypatch,
        "dataforseo_client_factory",
        lambda r: httpx.Response(200, json={"status_code": 40501, "tasks": []}),
    )
    with pytest.raises(clients.SourceError, match="dfs_40501"):
        await clients.dataforseo_explore(get_settings(), ["a"], 2826, LAST, LAST)
    _mock(monkeypatch, "dataforseo_client_factory", lambda r: httpx.Response(401))
    with pytest.raises(clients.AuthFailed):
        await clients.dataforseo_explore(get_settings(), ["a"], 2826, LAST, LAST)


# ── сбор и сборка недели (база) ───────────────────────────────────────────────────────────────


async def _phrase_rows(sm: SM) -> None:
    async with sm() as s, s.begin():
        s.add(
            FashionPhrase(
                axis="length",
                value="MIDI",
                category_key="BOTTOMS_SKIRTS",
                phrase_ru="юбка миди",
                baseline_ru="юбка",
                phrases_global={"GB": "midi skirt"},
            )
        )
        s.add(
            FashionPhrase(
                axis="material_look",
                value="SUEDE",
                category_key="BOTTOMS_SKIRTS",
                phrase_ru="замшевая юбка",
                baseline_ru="юбка",
                phrases_global={"GB": "suede skirt"},
            )
        )


async def test_collect_tick_end_to_end_and_keys_not_logged(
    sm: SM, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Тик: Wordstat по всем заданиям (2 года истории), DataForSEO (база + фразы в одном
    запросе), сборка недели. Миди растёт к прошлому году и в РФ, и в Европе; замша падает."""
    _keys_on(monkeypatch)
    await _phrase_rows(sm)

    def ws(req: httpx.Request) -> httpx.Response:
        phrase = json.loads(req.content)["phrase"]
        if phrase == "юбка":
            return _ws_reply(lambda i: 20000.0)
        if phrase == "юбка миди":
            return _ws_reply(lambda i: 3000.0 if i < 8 else 1000.0)
        return _ws_reply(lambda i: 300.0 if i < 8 else 1500.0)

    def dfs(req: httpx.Request) -> httpx.Response:
        kws = json.loads(req.content)[0]["keywords"]
        return _dfs_reply(
            kws,
            lambda k, i: {"skirt": 60.0, "midi skirt": 30.0 if i < 8 else 10.0}.get(k, 5.0),
        )

    ws_seen = _mock(monkeypatch, "wordstat_client_factory", ws)
    dfs_seen = _mock(monkeypatch, "dataforseo_client_factory", dfs)
    caplog.set_level(logging.DEBUG)
    out = await collect.tick(sm, get_settings(), now=NOW)
    assert out == {"wordstat": "ok", "dataforseo": "ok", "build": "ok"}
    assert len(ws_seen) == 3 * 4  # юбка, юбка миди, замшевая юбка × 4 региона
    assert len(dfs_seen) == 1
    assert json.loads(dfs_seen[0].content)[0]["keywords"] == ["skirt", "midi skirt", "suede skirt"]
    assert WS_KEY not in caplog.text and DFS_PASS not in caplog.text

    async with sm() as s:
        row = await s.scalar(select(FashionTrend).where(FashionTrend.week == WEEK))
        assert row is not None
        by = {(i["axis"], i["value"]): i for i in row.items}
        midi = trends.ValueTrend.from_json(by[("length", "MIDI")])
        suede = trends.ValueTrend.from_json(by[("material_look", "SUEDE")])
        assert midi.cls == "up" and trends.classify(midi.z["global"]) == "up"
        assert {trends.classify(midi.z[f]) for f in ("ru", "msk", "spb", "kzn")} == {"up"}
        assert suede.cls == "down"
        assert midi.z["audience"] is None and midi.z["supply"] is None  # своих данных нет
        # Каталога нет: в `in` нечего (вещей с миди нет), `out` от каталога не зависит.
        assert row.payload is not None and row.payload["in"] == []
        assert [(e["axis"], e["value"]) for e in row.payload["out"]] == [("material_look", "suede")]
        runs = {r.source: r for r in await s.scalars(select(FashionSourceRun))}
        assert runs["wordstat"].status == "ok" and runs["wordstat"].progress["complete"] is True
        assert runs["dataforseo"].status == "ok"
        n = await s.scalar(
            select(FashionSignalPoint.id)
            .where(FashionSignalPoint.key == fashion.dfs_base_key("skirt", "midi skirt"))
            .limit(1)
        )
        assert n is not None

    # Второй тик той же недели внешних запросов не делает.
    out2 = await collect.tick(sm, get_settings(), now=NOW + timedelta(hours=1))
    assert out2["wordstat"] == "complete" and out2["dataforseo"] == "complete"
    assert len(ws_seen) == 12 and len(dfs_seen) == 1


async def test_collect_429_resumes_next_tick(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    _keys_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "dataforseo_login", "")  # Европа без ключа
    await _phrase_rows(sm)
    calls = {"n": 0}

    def ws(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 3:
            return httpx.Response(429)
        return _ws_reply(lambda i: 100.0)

    _mock(monkeypatch, "wordstat_client_factory", ws)
    out = await collect.tick(sm, get_settings(), now=NOW)
    assert out["wordstat"] == "ok" and out["dataforseo"] == "no_key" and out["build"] == "ok"
    async with sm() as s:
        run = await s.get(FashionSourceRun, "wordstat")
        assert run is not None and run.progress["complete"] is False
        assert len(run.progress["done"]) == 2 and "квота" in (run.message or "")
    out2 = await collect.tick(sm, get_settings(), now=NOW + timedelta(hours=1))
    assert out2["wordstat"] == "ok" and calls["n"] == 3 + 10
    async with sm() as s:
        run = await s.get(FashionSourceRun, "wordstat")
        assert run is not None and run.progress["complete"] is True and run.message is None
    # Тик каждый час: собранная неделя — без запросов и без пересборки.
    out3 = await collect.tick(sm, get_settings(), now=NOW + timedelta(hours=2))
    assert out3 == {"wordstat": "complete", "dataforseo": "no_key", "build": "skipped"}
    assert calls["n"] == 3 + 10


async def test_collect_auth_error_and_disabled(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    _keys_on(monkeypatch)
    await _phrase_rows(sm)
    seen = _mock(monkeypatch, "wordstat_client_factory", lambda r: httpx.Response(403))
    _mock(monkeypatch, "dataforseo_client_factory", lambda r: httpx.Response(500))
    out = await collect.tick(sm, get_settings(), now=NOW)
    assert out["wordstat"] == "error" and len(seen) == 1  # дальше в этот прогон не ходим
    assert out["build"] == "ok"  # сборка из того, что есть
    async with sm() as s:
        run = await s.get(FashionSourceRun, "wordstat")
        assert run is not None and run.status == "error" and run.message == "http_403"
        # Все запросы DataForSEO упали — это ошибка, а не «ок» (tester L1).
        dfs = await s.get(FashionSourceRun, "dataforseo")
        assert dfs is not None and dfs.status == "error" and dfs.message == "http_500"
    # Через час к закрытой учётке не идём: источник погашен до следующей недели (tester M1).
    out_next = await collect.tick(sm, get_settings(), now=NOW + timedelta(hours=1))
    assert out_next["wordstat"] == "halted" and len(seen) == 1
    monkeypatch.setattr(get_settings(), "fashion_trends_enabled", False)
    out2 = await collect.tick(sm, get_settings(), now=NOW)
    assert out2 == {"wordstat": "disabled", "dataforseo": "disabled", "build": "disabled"}
    assert len(seen) == 1


# ── каталог, наши сигналы, добор ──────────────────────────────────────────────────────────────


async def _catalog(sm: SM) -> dict[str, list[int]]:
    """Два магазина: юбки миди (замша у одной), свитеры, босоножки. У всех превью."""
    keys = list(CONNECTORS)[:2]
    out: dict[str, list[int]] = {"midi": [], "other": [], "sandals": []}
    async with sm() as s, s.begin():
        await seed_categories(s)
        stores = []
        for i, key in enumerate(keys):
            st = ShopStore(
                connector_key=key,
                network=ShopNetwork.ADMITAD,
                external_id=f"e{i}",
                name=f"Магазин {i}",
                placement=ShopPlacement.MAIN,
                cities=[],
                enabled=True,
                ready_for_feed=True,
            )
            s.add(st)
            await s.flush()
            stores.append(st)
        spec = [
            ("midi", "BOTTOMS_SKIRTS", {"text_length": "MIDI"}),
            ("midi", "BOTTOMS_SKIRTS", {"text_length": "MIDI"}),
            ("midi", "DRESSES_DRESSES", {"text_length": "MIDI"}),
            ("midi", "BOTTOMS_SKIRTS", {"text_length": "MIDI"}),
            ("midi", "BOTTOMS_SKIRTS", {"text_length": "MIDI"}),
            ("midi", "BOTTOMS_SKIRTS", {"text_length": "MIDI"}),
            ("other", "TOPS_SWEATERS", {}),
            ("sandals", "FOOTWEAR_SANDALS", {"text_length": "MIDI"}),
        ]
        for n, (tag, cat, feat) in enumerate(spec):
            st = stores[n % 2]
            p = ShopProduct(
                store_id=st.id,
                external_key=f"p{n}",
                title=f"Вещь {n}",
                price=1990,
                pictures=[{"src": f"https://cdn.example/{n}.jpg", "preview_key": f"shop/{n}.jpg"}],
                out_url="https://ad.example/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                category_key=cat,
            )
            s.add(p)
            await s.flush()
            s.add(ShopProductFeatures(product_id=p.id, store_id=st.id, **feat))
            out[tag].append(p.id)
    return out


async def test_catalog_counts_and_supply(sm: SM) -> None:
    await _catalog(sm)
    async with sm() as s:
        counts = await fashion.catalog_counts(s, get_settings(), NOW)
    cats, new = counts[("length", "MIDI")]
    assert cats == {"BOTTOMS_SKIRTS": 5, "DRESSES_DRESSES": 1, "FOOTWEAR_SANDALS": 1}
    assert new == 7  # все только что появились
    assert sum(counts[("length", "")][0].values()) == 8
    supply = fashion.supply_signals(counts)
    assert supply[("length", "MIDI")] == pytest.approx(0.0, abs=1e-9)  # новинки = каталог


async def test_trend_pool_extra_filters_and_limits(sm: SM) -> None:
    """Добор: только значения тренда и его категории, без дублей, не больше 4 на группу, сезон
    по погоде (босоножки в холод — нет), без товаров из постов 14 дней."""
    ids = await _catalog(sm)
    entries = [("length", "MIDI", ["BOTTOMS_SKIRTS", "FOOTWEAR_SANDALS"])]
    pool: autopost_service.Pool = {}
    boxed: set[int] = set()
    async with sm() as s:
        first_skirt = await s.get(ShopProduct, ids["midi"][0])
        assert first_skirt is not None
        pool[first_skirt.id] = (first_skirt, "BOTTOMS")
        added = await autopost_service._trend_pool_extra(
            s, NOW, pool, boxed, entries, Conditions(t_ref=5.0)
        )
    skirts = [pid for pid, (p, _g) in pool.items() if p.category_key == "BOTTOMS_SKIRTS"]
    assert added == 4 and len(skirts) == 5  # в пуле была одна, добрали 4 (из 4 оставшихся)
    assert not [p for p, _g in pool.values() if p.category_key == "FOOTWEAR_SANDALS"]
    assert not [p for p, _g in pool.values() if p.category_key == "DRESSES_DRESSES"]
    assert not boxed
    async with sm() as s:
        assert (
            await autopost_service._trend_pool_extra(s, NOW, {}, set(), [], Conditions(t_ref=5.0))
            == 0
        )


async def test_trends_for_look_flag_and_weather(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    async with sm() as s, s.begin():
        s.add(
            FashionTrend(
                week=WEEK - timedelta(weeks=1),  # прошлонедельные ещё годны
                items=[
                    _vt("length", "MIDI", 0.7, catalog={"FOOTWEAR_SANDALS": 2}).as_json(),
                    _vt("color", "RED", 0.5, catalog={"TOPS_SWEATERS": 2}).as_json(),
                ],
            )
        )
    async with sm() as s:
        assert await fashion.trends_for_look(s, get_settings(), None, now=NOW) is None
        monkeypatch.setattr(get_settings(), "fashion_trends_enabled", True)
        block = await fashion.trends_for_look(s, get_settings(), Conditions(t_ref=3.0), now=NOW)
        assert block is not None and block["version"] == "2026-W41"
        assert [e["value"] for e in block["in"]] == ["red"]  # босоножки в +3° не в счёт
        stale = await fashion.trends_for_look(s, get_settings(), None, now=NOW + timedelta(weeks=2))
        assert stale is None


async def test_recent_accents_from_posts(sm: SM) -> None:
    async with sm() as s, s.begin():
        for i, acc in enumerate(
            [[{"axis": "color", "value": "RED"}], [], [{"axis": "color", "value": "RED"}]]
        ):
            s.add(
                AutopostPost(
                    kind="daily_look",
                    status="rejected",
                    for_date=date(2026, 10, 1 + i),
                    data={"stylist": {"accents": acc}},
                )
            )
    async with sm() as s:
        assert await fashion.recent_accents(s) == [{"axis": "color", "value": "red"}]


# ── API страницы «Мода» ───────────────────────────────────────────────────────────────────────


async def _users(sm: SM, monkeypatch: pytest.MonkeyPatch) -> tuple[int, int, int]:
    async with sm() as s, s.begin():
        owner = User(phone="+79990009001", is_moderator=True, name="Владелец")
        mod = User(phone="+79990009002", is_moderator=True, name="Оля")
        plain = User(phone="+79990009003")
        s.add_all([owner, mod, plain])
        await s.flush()
        ids = (owner.id, mod.id, plain.id)
    monkeypatch.setattr(get_settings(), "admin_user_id", ids[0])
    return ids


async def test_api_rights(api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, mod, plain = await _users(sm, monkeypatch)
    assert (await api.get("/admin/fashion", headers=_auth(plain))).status_code == 403
    r = await api.get("/admin/fashion", headers=_auth(mod))
    assert r.status_code == 200
    page = r.json()
    assert page["guide"] is None and page["week"] is None and page["enabled"] is False
    assert [x["source"] for x in page["sources"]] == [
        "wordstat",
        "dataforseo",
        "audience",
        "supply",
    ]
    assert {x["status"] for x in page["sources"]} == {"disabled"}
    for method, url, body in [
        ("put", "/admin/fashion/guide", {"text": "x"}),
        ("put", "/admin/fashion/overrides", {"axis": "color", "value": "RED", "mode": "off"}),
        ("post", "/admin/fashion/phrases", {"axis": "color", "value": "RED", "phrase_ru": "аа"}),
        ("patch", "/admin/fashion/phrases/1", {"enabled": False}),
        ("post", "/admin/fashion/rebuild", None),
    ]:
        r = await api.request(method, url, json=body, headers=_auth(mod))
        assert r.status_code == 403, url
    assert (await api.get("/admin/fashion/phrases", headers=_auth(mod))).status_code == 200


async def test_api_guide_versions(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _mod, _ = await _users(sm, monkeypatch)
    h = _auth(owner)
    r = await api.put("/admin/fashion/guide", json={"text": "   "}, headers=h)
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    assert r.json()["message"] and r.json()["status_code"] == 422
    first = (await api.put("/admin/fashion/guide", json={"text": "Гайд один"}, headers=h)).json()
    assert first["updated_by"] == "Владелец" and first["text"] == "Гайд один"
    second = (await api.put("/admin/fashion/guide", json={"text": " Гайд два "}, headers=h)).json()
    page = (await api.get("/admin/fashion", headers=h)).json()
    assert page["guide"]["id"] == second["id"] and page["guide"]["text"] == "Гайд два"
    assert [g["id"] for g in page["guide_history"]] == [first["id"]]
    assert page["guide_history"][0]["preview"] == "Гайд один"
    assert page["guide_history"][0]["updated_by"] == "Владелец"
    async with sm() as s:
        assert await fashion.active_guide_text(s) == "Гайд два"
        active = list(await s.scalars(select(FashionGuide).where(FashionGuide.is_active)))
        assert len(active) == 1
        actions = set(await s.scalars(select(AdminAuditLog.action)))
    assert AdminAuditAction.FASHION_GUIDE_UPDATE in actions


async def test_api_overrides_phrases_and_rebuild(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, mod, _ = await _users(sm, monkeypatch)
    h = _auth(owner)
    await _catalog(sm)
    # Словарь: создать, найти, поправить, ошибки.
    body = {
        "axis": "length",
        "value": "midi",
        "category_key": "BOTTOMS_SKIRTS",
        "phrase_ru": "Юбка  Миди",
        "baseline_ru": "юбка",
        "phrases_global": {"gb": "midi skirt"},
        "enabled": True,
    }
    r = await api.post("/admin/fashion/phrases", json=body, headers=h)
    assert r.status_code == 201, r.text
    ph = r.json()
    assert ph["value"] == "MIDI" and ph["phrase_ru"] == "юбка миди"
    assert ph["phrases_global"] == {"GB": "midi skirt"}
    assert (await api.post("/admin/fashion/phrases", json=body, headers=h)).status_code == 409
    bad = {**body, "phrase_ru": "юбка в пол", "value": "PURPLE"}
    r = await api.post("/admin/fashion/phrases", json=bad, headers=h)
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    bad_cat = {**body, "phrase_ru": "юбка в пол", "category_key": "NOPE"}
    assert (await api.post("/admin/fashion/phrases", json=bad_cat, headers=h)).status_code == 422
    r = await api.patch(f"/admin/fashion/phrases/{ph['id']}", json={"enabled": False}, headers=h)
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = await api.patch("/admin/fashion/phrases/999", json={"enabled": False}, headers=h)
    assert r.status_code == 404
    r = await api.get("/admin/fashion/phrases?q=МИДИ&axis=length", headers=_auth(mod))
    assert r.json()["total"] == 1 and r.json()["items"][0]["id"] == ph["id"]
    # `%` во вводе — буква, а не шаблон (security L3).
    r = await api.get("/admin/fashion/phrases?q=%25", headers=_auth(mod))
    assert r.json()["total"] == 0
    r = await api.patch(f"/admin/fashion/phrases/{ph['id']}", json={"enabled": True}, headers=h)

    # Точки Wordstat: миди растёт. Пересборка без внешних вызовов.
    async with sm() as s, s.begin():
        for region in vocab.WORDSTAT_REGIONS.values():
            await fashion.upsert_points(
                s, "wordstat", "юбка", region, _weeks(LAST, 60, lambda i: 10000.0)
            )
            await fashion.upsert_points(
                s,
                "wordstat",
                "юбка миди",
                region,
                _weeks(LAST, 60, lambda i: 3000.0 if i < 8 else 800.0),
            )
    real_now = fashion._now
    monkeypatch.setattr(fashion, "_now", lambda: NOW)
    r = await api.post("/admin/fashion/rebuild", headers=h)
    assert r.status_code == 200, r.text
    week = r.json()
    assert week["week"] == "2026-W42"
    (item,) = week["items"]
    assert item["axis"] == "length" and item["value"] == "MIDI" and item["cls"] == "up"
    assert item["signals"]["ru"] == "up" and item["signals"]["global"] is None
    assert item["catalog_count"] == 5 and item["in_payload"] is True and item["override"] is None
    assert week["payload"]["in"][0]["value"] == "midi"
    raw = json.dumps(week)
    assert "3000" not in raw and "10000" not in raw  # сырые частотности наружу не выходят

    r = await api.put(
        "/admin/fashion/overrides",
        json={"axis": "length", "value": "MIDI", "mode": "off"},
        headers=h,
    )
    assert r.status_code == 200 and r.json() == {"ok": True}
    r = await api.put(
        "/admin/fashion/overrides",
        json={"axis": "length", "value": "NOPE", "mode": "on"},
        headers=h,
    )
    assert r.status_code == 422
    page = (await api.get("/admin/fashion", headers=h)).json()
    (item,) = page["week"]["items"]
    assert item["override"] == "off" and item["in_payload"] is False
    assert page["week"]["payload"] is None
    runs = {x["source"]: x for x in page["sources"]}
    assert runs["audience"]["status"] == "ok" and runs["supply"]["status"] == "ok"
    await api.put(
        "/admin/fashion/overrides",
        json={"axis": "length", "value": "MIDI", "mode": None},
        headers=h,
    )
    page = (await api.get("/admin/fashion", headers=h)).json()
    assert page["week"]["items"][0]["override"] is None
    monkeypatch.setattr(fashion, "_now", real_now)
