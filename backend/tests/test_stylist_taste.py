"""Волна 4, шаг 7 (`18-wave4-spec.md`): сквозной вкус — сказанное Нити в лупе, реакции на образы
Нити и «Сегодня» во вкусе ленты, показы вещей ответа, «Что учитываю в образах»."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import ShopInteractionOutcome
from app.models.look import Look
from app.models.new_accent import ShopView, StylistMemory
from app.models.shop import ShopProduct
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent, random_id
from app.models.user import User
from app.services import look_reaction, style_service, taste_context
from app.services.storage import MemoryStorageProvider
from app.services.stylist import memory, prefs, reactions, thread
from tests.test_stylist_answer import (
    ROUTE_OK,
    SM,
    WRITE_OK,
    FakeProvider,
    _ask,
    _catalog,
    _run,
    _user,
)

HEELS = {"axis": "avoid", "value": "heels", "polarity": "dislike"}
GREEN = {"axis": "color", "value": "GREEN", "polarity": "like"}


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", True)
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "feed_signals_enabled", True)


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


# ── слой Нити в лупе ──────────────────────────────────────────────────────────────────────────


def test_apply_layers_over_moodboard() -> None:
    lens = {"families": ["BLACK", "GREEN"], "axes": {"length": {"SHORT": 0.6}}, "avoid": ["prints"]}
    out = prefs.apply(
        lens,
        [
            {"axis": "length", "value": "SHORT", "polarity": "dislike"},
            GREEN,
            {"axis": "print", "value": "FLORAL", "polarity": "like"},
            HEELS,
        ],
    )
    assert out == {
        "families": ["GREEN", "BLACK"],  # любимый цвет — первой семьёй
        "axes": {"print": {"FLORAL": 1.0}},  # «короткое» ушло с оси
        "avoid": ["mini", "heels"],  # «Принты» сняты любовью к цветам, «Мини» — у короткого
    }
    # Без слоя лупа та же; без мудборда и слоя — пусто.
    assert prefs.apply(lens, []) == lens
    assert prefs.apply(None, []) is None
    assert prefs.apply(None, [{**HEELS, "polarity": "like"}]) is None


def test_normalize_and_merge_newest_wins() -> None:
    raw = [
        HEELS,
        {"axis": "color", "value": "heels", "polarity": "like"},  # код не той оси
        {"axis": "style", "value": "BOLD", "polarity": "maybe"},
        HEELS,  # повтор
        "мусор",
    ]
    assert prefs.normalize(raw) == [HEELS]
    prev = prefs.merge([], [HEELS, GREEN], at=datetime(2026, 10, 1, tzinfo=UTC))
    back = prefs.merge(prev, [{**HEELS, "polarity": "like"}], at=datetime(2026, 10, 2, tzinfo=UTC))
    assert [(p["value"], p["polarity"], p["at"]) for p in back] == [
        ("GREEN", "like", "2026-10-01"),
        ("heels", "like", "2026-10-02"),  # передумала — последнее слово её, без дубля
    ]
    many = [
        {"axis": "silhouette", "value": v, "polarity": "like"} for v in prefs.WORDS["silhouette"]
    ]
    many += [{"axis": "print", "value": v, "polarity": "like"} for v in prefs.WORDS["print"]]
    many += [{"axis": "length", "value": v, "polarity": "like"} for v in prefs.WORDS["length"]]
    assert len(prefs.merge([], many)) == prefs.KEEP


async def test_said_in_question_reaches_lens_now_and_clear_forgets(sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990420001")
    async with sm() as s:
        assert await style_service.lens_for(s, redis, uid) is None  # пустая лупа уже в кэше
    prov = FakeProvider(route_question={**ROUTE_OK, "prefs": [HEELS, GREEN]}, write_answer=WRITE_OK)
    row = await _run(
        sm, redis, await _ask(sm, redis, uid, text="Не ношу каблуки, люблю зелёный"), prov
    )
    assert row.status == "done"
    async with sm() as s:
        lens = await style_service.lens_for(s, redis, uid)
        mem = await s.get(StylistMemory, uid)
    assert lens is not None and lens["avoid"] == ["heels"] and lens["families"] == ["GREEN"]
    assert mem is not None and [p["value"] for p in mem.facts["prefs"]] == ["heels", "GREEN"]
    # Словарь — в системном промпте, коды — перечислением в схеме разбора.
    route_body = prov.bodies[0]
    assert "Словарь prefs" in route_body["system"][0]["text"]
    route_tool = next(t for t in route_body["tools"] if t["name"] == "route_question")
    value_schema = route_tool["input_schema"]["properties"]["prefs"]["items"]["properties"]["value"]
    assert "heels" in value_schema["enum"] and "GREEN" in value_schema["enum"]

    async with sm() as s, s.begin():
        await thread.clear(s, uid)
    await style_service.forget(redis, uid)
    async with sm() as s:
        assert await style_service.lens_for(s, redis, uid) is None


async def test_memory_update_keeps_prefs(sm: SM, redis: Any) -> None:
    """Выжимка памяти пересобирает факты — сказанное о вкусе при этом не теряется."""
    uid = await _user(sm, "+79990420002")
    prov = FakeProvider(
        route_question={**ROUTE_OK, "prefs": [GREEN]},
        write_answer=WRITE_OK,
        write_memory={"summary": "Любит зелёное.", "likes": [], "dislikes": [], "occasions": []},
    )
    await _run(sm, redis, await _ask(sm, redis, uid, text="Люблю зелёный"), prov)
    assert await memory.update(sm, get_settings(), prov, uid)
    async with sm() as s:
        mem = await s.get(StylistMemory, uid)
    assert mem is not None and [p["value"] for p in mem.facts["prefs"]] == ["GREEN"]


# ── реакции и показы во вкус ленты ────────────────────────────────────────────────────────────


async def _decisions(sm: SM, uid: int) -> list[tuple[ShopInteractionOutcome, str | None]]:
    async with sm() as s:
        rows = (
            await s.scalars(
                select(ShopInteraction)
                .where(ShopInteraction.user_id == uid)
                .order_by(ShopInteraction.id)
            )
        ).all()
    return [(r.outcome, r.ui) for r in rows]


async def test_nit_reactions_and_shown_items_feed_taste(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990420003")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть сегодня?"), prov)
    look = (row.payload or {})["looks"][0]
    pids = sorted({int(m["pid"]) for m in look["members"] if m.get("pid")})
    assert pids

    async with sm() as s:
        views = (await s.scalars(select(ShopView).where(ShopView.user_id == uid))).all()
    assert views and {v.ui for v in views} == {"stylist"}

    settings, storage = get_settings(), MemoryStorageProvider()
    async with sm() as s, s.begin():
        await reactions.like(s, storage, settings, user_id=uid, answer_id=row.id, n=0)
    async with sm() as s, s.begin():  # повтор ♥ — без новых строк
        await reactions.like(s, storage, settings, user_id=uid, answer_id=row.id, n=0)
    assert await _decisions(sm, uid) == [(ShopInteractionOutcome.HEART, "stylist")] * len(pids)

    async with sm() as s, s.begin():  # «Не по погоде» после ♥ — снять сердце, минуса нет
        await reactions.meh(s, user_id=uid, answer_id=row.id, n=0, reasons=["not_weather"])
    async with sm() as s, s.begin():  # «Не мой стиль» — слабый минус
        await reactions.meh(s, user_id=uid, answer_id=row.id, n=0, reasons=["not_my_style"])
    got = (await _decisions(sm, uid))[len(pids) :]
    assert got == [(ShopInteractionOutcome.UNHEART, "stylist")] * len(pids) + [
        (ShopInteractionOutcome.SKIP, "stylist")
    ] * len(pids)


async def test_today_reaction_feeds_taste(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990420004")
    async with sm() as s, s.begin():
        pid = await s.scalar(select(ShopProduct.id).limit(1))
        assert pid is not None
        lk = Look(user_id=uid, kind="daily", daily_on=date.today(), shop_slot_product_id=pid)
        s.add(lk)
        await s.flush()
        look_id = lk.id
    for reaction, reasons in (("like", []), ("meh", ["no_such_items"]), ("meh", ["too_bold"])):
        async with sm() as s, s.begin():
            await look_reaction.react(
                s, user_id=uid, look_id=look_id, reaction=reaction, reasons=reasons
            )
    assert await _decisions(sm, uid) == [
        (ShopInteractionOutcome.HEART, "today"),
        (ShopInteractionOutcome.UNHEART, "today"),  # «нет таких вещей» — не про вкус
        (ShopInteractionOutcome.SKIP, "today"),
    ]


async def test_signals_off_writes_nothing(
    sm: SM, redis: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", False)
    await _catalog(sm)
    uid = await _user(sm, "+79990420005")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    async with sm() as s, s.begin():
        await reactions.like(
            s, MemoryStorageProvider(), get_settings(), user_id=uid, answer_id=row.id, n=0
        )
    assert await _decisions(sm, uid) == []
    async with sm() as s:
        assert (await s.scalars(select(ShopView).where(ShopView.user_id == uid))).first() is None


# ── «Что учитываю в образах» и контекст Нити ──────────────────────────────────────────────────


async def test_taste_context_words(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990420006")
    async with sm() as s, s.begin():
        pid = await s.scalar(select(ShopProduct.id).limit(1))
        s.add(
            Look(
                user_id=uid,
                kind="daily",
                daily_on=date.today(),
                shop_slot_product_id=pid,
                reaction="meh",
                reaction_reasons=["not_my_style"],
                reacted_at=datetime.now(UTC),
            )
        )
        s.add(ShopOutIntent(id=random_id(), user_id=uid, category_key="BAGS_BAGS", surface="feed"))
        await memory.save_prefs(s, uid, [HEELS])
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        ctx = await taste_context.build(s, redis, get_settings(), user)
    lines = ctx.lines()
    assert lines[0] == "сказала сама: не предлагаю: каблуки"
    assert any(
        line.startswith("образ на сегодня: ") and "не очень (не мой стиль)" in line
        for line in lines
    )
    assert any(line.startswith("уходила в магазин за: ") for line in lines)
    assert all("—" not in line for line in lines)  # без длинного тире: модель его повторит


async def test_explain_shows_nit_and_drops_it(api: httpx.AsyncClient, sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990420007")
    async with sm() as s, s.begin():
        await memory.save_prefs(s, uid, [HEELS, GREEN])
    r = await api.get("/style/explain", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert [p["label"] for p in r.json()["nit"]] == ["люблю: зелёный", "не предлагаю: каблуки"]
    async with sm() as s:
        assert (await style_service.lens_for(s, redis, uid) or {}).get("avoid") == ["heels"]

    assert (await api.delete("/style/nit/avoid/heels", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        lens = await style_service.lens_for(s, redis, uid)
    assert lens == {"families": ["GREEN"], "axes": {}, "avoid": []}  # кэш сброшен сразу
    assert [
        p["value"] for p in (await api.get("/style/explain", headers=_auth(uid))).json()["nit"]
    ] == ["GREEN"]
    assert (await api.delete("/style/nit", headers=_auth(uid))).status_code == 204
    assert (await api.get("/style/explain", headers=_auth(uid))).json()["nit"] == []
    async with sm() as s:
        assert await style_service.lens_for(s, redis, uid) is None
