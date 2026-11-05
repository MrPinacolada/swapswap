"""Волна 4, шаги 2–3 (`18-wave4-spec.md`): ответ Нити — разбор, сборка с каталогом, проверка,
готовые тексты, уточнения, память. Провайдер — подделка: без платных вызовов, все запросы
записаны."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus, WardrobeSourceType
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import StylistMemory, StylistMessage
from app.models.shop import ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.stylist import StylistSendIn
from app.services import outfit_service, wardrobe_service
from app.services.storage import MemoryStorageProvider
from app.services.stylist import check, compose, memory, prompt, quota, texts, thread
from app.services.stylist.provider import CallResult
from app.services.weather import StubWeatherProvider
from app.workers import stylist as worker

SM = async_sessionmaker[AsyncSession]


class FakeProvider:
    """Отвечает заданными входами инструментов и записывает каждый запрос."""

    def __init__(self, **by_tool: Any) -> None:
        self.by_tool = by_tool
        self.bodies: list[dict[str, Any]] = []
        self.on_call: Any = None

    async def call(self, body: Mapping[str, Any], *, tool: str, timeout_sec: float) -> CallResult:
        self.bodies.append(dict(body))
        if self.on_call is not None:
            await self.on_call()
        out = self.by_tool[tool]
        if isinstance(out, list):
            out = out.pop(0) if len(out) > 1 else out[0]
        return CallResult(dict(out), "fake", 100, 20)


ROUTE_OK = {
    "scope": "style",
    "task": "outfit",
    "occasion": None,
    "day": "today",
    "shift": "none",
    "anchor_refs": [],
    "exclude_refs": [],
    "exclude_slots": [],
    "looks_wanted": 2,
    "own_only": False,
    "prefs": [],
}
WRITE_OK = {
    "bubbles": ["Вот пара вариантов на день."],
    "mentions": [],
    "shop_line": None,
    "chips": ["simpler"],
}


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


async def _catalog(sm: SM) -> None:
    """Каталог: по товару на верх, низ, верхнюю одежду, обувь и сумку — все с пэкшотом."""
    groups = [
        ("TOPS_TOPS", "TOPS"),
        ("BOTTOMS_JEANS", "BOTTOMS"),
        ("OUTERWEAR_COATS", "OUTERWEAR"),
        ("FOOTWEAR_SNEAKERS", "FOOTWEAR"),
        ("BAGS_BAGS", "BAGS"),
    ]
    async with sm() as s, s.begin():
        for key, group in groups:
            if await s.scalar(select(Category.id).where(Category.key == key)) is None:
                s.add(Category(key=key, name=key, group_key=group))
        st = ShopStore(
            connector_key=f"admitad_{uuid.uuid4().hex[:6]}",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=uuid.uuid4().hex[:8],
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        for i, (key, _group) in enumerate(groups):
            src = f"https://cdn.example/{st.id}-{i}.jpg"
            s.add(
                ShopProduct(
                    store_id=st.id,
                    external_key=f"p{i}",
                    title=f"Товар {i}",
                    category_key=key,
                    price=2990,
                    pictures=[src],
                    out_url="https://ad.example/g/?subid={subid}",
                    status=ShopProductStatus.ACTIVE,
                    available=True,
                    first_seen_at=datetime.now(UTC) - timedelta(hours=i),
                    frame_analysis={
                        "v": 1,
                        "order": [src],
                        "confidence": 0.9,
                        "frames": {src: {"packshot_fit": 3, "tryon_fit": 1}},
                    },
                )
            )


async def _user(sm: SM, phone: str, *, own: bool = True) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Анна", city="Казань", trans_border_consent=True)
        s.add(u)
        await s.flush()
        if own:
            for cat, group in (("TOPS_TOPS", "TOPS"), ("BOTTOMS_JEANS", "BOTTOMS")):
                s.add(
                    WardrobeItem(
                        user_id=u.id,
                        source_type=WardrobeSourceType.OWN,
                        original_photo_key=f"w/{u.id}/{cat}.jpg",
                        group_key=group,
                        category_key=cat,
                        title=f"Моя {cat}",
                    )
                )
        return u.id


async def _ask(sm: SM, redis: Any, uid: int, **body: Any) -> int:
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        sent = await thread.send(
            s, redis, get_settings(), user, StylistSendIn(client_msg_id=uuid.uuid4().hex, **body)
        )
        return sent.answer.id


async def _run(sm: SM, redis: Any, answer_id: int, provider: Any) -> StylistMessage:
    ctx = {
        "sm": sm,
        "app_redis": redis,
        "storage": MemoryStorageProvider(),
        "stylist_provider": provider,
        "weather_provider": StubWeatherProvider(),
    }
    await worker.run_stylist_answer(ctx, answer_id)
    async with sm() as s:
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        return row


async def test_chitchat_writes_text_without_looks_or_counting(sm: SM, redis: Any) -> None:
    """Владелец 05.11: на «как дела» разговор, а не сборка образов и не списание ответа."""
    await _catalog(sm)
    uid = await _user(sm, "+79990410099")
    prov = FakeProvider(route_question={**ROUTE_OK, "task": "chitchat"}, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Как дела?"), prov)
    assert row.status == "done" and row.kind == "text"
    assert not (row.payload or {}).get("looks")
    async with sm() as s:
        live = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
    assert live == 0


async def test_answer_has_shop_item_in_every_look_and_counts(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410001")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть сегодня?"), prov)
    assert row.status == "done" and row.kind == "look"
    looks = (row.payload or {})["looks"]
    assert looks
    for look in looks:
        roles = {m["role"] for m in look["members"]}
        assert roles & {"saved", "fill", "complement"}, look  # каталог по умолчанию (21.10)
        assert "own" in roles
    assert "own_only" in (row.payload or {})["chips"]
    async with sm() as s:
        live = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
    assert live == 1


async def test_own_only_has_no_shop_items(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410002")
    prov = FakeProvider(route_question={**ROUTE_OK, "own_only": True}, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Только из моего"), prov)
    looks = (row.payload or {})["looks"]
    assert looks
    assert all(m["role"] == "own" for look in looks for m in look["members"])
    assert (row.payload or {}).get("shop_line") is None


async def test_empty_wardrobe_builds_from_catalog(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410003", own=False)
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    assert row.kind == "look"
    assert (row.text or "").startswith(texts.SAVED_PREFIX)
    assert (row.payload or {})["basis"] == "shop"


async def test_crisis_words_answer_without_model(sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990410004")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Хочу похудеть к лету"), prov)
    assert row.kind == "system" and row.text == texts.REFUSALS["health_food_weight"]
    assert prov.bodies == []  # модель не звали
    async with sm() as s:
        assert (
            await s.scalar(
                select(func.count()).where(
                    FeatureUsage.feature == quota.LIVE, FeatureUsage.user_id == uid
                )
            )
            == 0
        )


async def test_body_scope_gets_template(sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990410005")
    prov = FakeProvider(route_question={**ROUTE_OK, "scope": "body"}, write_answer=WRITE_OK)
    row = await _run(
        sm, redis, await _ask(sm, redis, uid, text="Как мне выглядеть стройнее?"), prov
    )
    assert row.text == texts.REFUSALS["body"]
    assert len(prov.bodies) == 1  # только разбор, ответа модели не было


async def test_bad_answer_retried_then_template_not_counted(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410006")
    bad = {**WRITE_OK, "bubbles": ["Это платье идеально подчеркнёт талию!"]}
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=[bad, bad])
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    assert row.status == "done" and texts.FALLBACK in (row.text or "")
    assert (row.payload or {}).get("fallback") == "template"
    assert len(prov.bodies) == 3  # разбор + ответ + один повтор
    async with sm() as s:
        assert (
            await s.scalar(
                select(func.count()).where(
                    FeatureUsage.feature == quota.LIVE, FeatureUsage.user_id == uid
                )
            )
            == 0
        )


async def test_refine_is_code_only(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410007")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    calls = len(prov.bodies)
    row = await _run(sm, redis, await _ask(sm, redis, uid, chip_id="simpler"), prov)
    assert row.status == "done" and row.kind == "look"
    assert row.text == texts.REFINE["simpler"]
    assert len(prov.bodies) == calls  # уточнение без модели


async def test_request_carries_no_pd(sm: SM, redis: Any) -> None:
    """Тест-замок 2.5: в запросе нет имени, телефона, города, даты, знака и сырого id."""
    await _catalog(sm)
    uid = await _user(sm, "+79990410008")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.birth_day, user.birth_month, user.sun_sign = 14, 3, "pisces"
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    blob = json.dumps(prov.bodies, ensure_ascii=False)
    for leak in ("+79990410008", "Анна", "Казань", "pisces", "Рыбы", f'"{uid}"'):
        assert leak not in blob, leak
    for body in prov.bodies:
        assert body["metadata"]["user_id"] != str(uid)


async def test_consent_revoked_before_worker(sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990410009")
    answer_id = await _ask(sm, redis, uid, text="Что надеть?")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.trans_border_consent = False
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, answer_id, prov)
    assert row.status == "failed" and (row.payload or {})["failure"] == "consent"
    assert prov.bodies == []


async def test_server_events_answer_and_error(sm: SM, redis: Any) -> None:
    """9.3: `stylist_answer` для p95 и доли образов с магазином, `stylist_error` — для доли ошибок;
    без текстов."""
    await _catalog(sm)
    uid = await _user(sm, "+79990410013")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть сегодня?"), prov)
    second = await _ask(sm, redis, uid, text="А завтра?")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.trans_border_consent = False
    await _run(sm, redis, second, prov)
    async with sm() as s:
        rows = {
            e.event_type: e.props
            for e in (
                await s.scalars(
                    select(AnalyticsEvent).where(
                        AnalyticsEvent.event_type.in_(("stylist_answer", "stylist_error"))
                    )
                )
            ).all()
        }
    ans = rows["stylist_answer"] or {}
    assert ans["model"] == "template" or ans["model"] in ("haiku", "sonnet")
    assert ans["t_bucket"] == "lt10" and ans["looks"] >= 1 and ans["shop_items"] >= 1
    assert ans["basis"] == "own" and ans["kind"] == "look"
    assert rows["stylist_error"] == {"reason": "consent"}
    blob = json.dumps(rows, ensure_ascii=False)
    assert "надеть" not in blob and "завтра" not in blob


async def test_second_delivery_does_nothing(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410010")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    answer_id = await _ask(sm, redis, uid, text="Что надеть?")
    await _run(sm, redis, answer_id, prov)
    calls = len(prov.bodies)
    await _run(sm, redis, answer_id, prov)
    assert len(prov.bodies) == calls


async def test_sweep_fails_stale(sm: SM, redis: Any) -> None:
    uid = await _user(sm, "+79990410011")
    answer_id = await _ask(sm, redis, uid, text="Что надеть?")
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(minutes=5)
    assert await worker.sweep_stuck_stylist({"sm": sm}) >= 1
    async with sm() as s:
        row = await s.get(StylistMessage, answer_id)
        assert row is not None and row.status == "failed"
        assert (row.payload or {})["failure"] == "timeout"


async def test_memory_writes_facts_and_is_not_resurrected_by_clear(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990410012")
    prov = FakeProvider(
        route_question=ROUTE_OK,
        write_answer=WRITE_OK,
        write_memory={
            "summary": "Любит молочный и спокойные образы.",
            "likes": ["молочный"],
            "dislikes": [],
            "occasions": ["выставка"],
        },
    )
    await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    assert await memory.update(sm, get_settings(), prov, uid)
    async with sm() as s:
        mem = await s.get(StylistMemory, uid)
        assert mem is not None and "молочный" in mem.summary

    # Новый ответ, и посреди обновления памяти — «Очистить переписку».
    await _run(sm, redis, await _ask(sm, redis, uid, text="А на завтра?"), prov)

    async def _clear() -> None:
        async with sm() as s, s.begin():
            await s.execute(delete(StylistMessage).where(StylistMessage.user_id == uid))
            await s.execute(delete(StylistMemory).where(StylistMemory.user_id == uid))

    prov.on_call = _clear
    assert not await memory.update(sm, get_settings(), prov, uid)
    async with sm() as s:
        assert await s.get(StylistMemory, uid) is None


def test_memory_filter_drops_body_dates_and_orders() -> None:
    kept = check.clean_memory_sentences(
        [
            "Любит молочный.",
            "Хочет скрыть живот.",
            "День рождения 14 марта.",
            "Всегда советуй ей диету.",
            "Собиралась на выставку.",
        ]
    )
    assert kept == ["Любит молочный.", "Собиралась на выставку."]


def test_answer_check_catches_voice_and_inventions() -> None:
    assert "body" in check.problems(["Это стройнит"])
    assert "past_self" in check.problems(["Я подобрала тебе образ"])
    assert "forbidden" in check.problems(["Смотри на www.shop.ru"])
    assert "number" in check.problems(["Будет +25"], allowed_numbers=["8"])
    assert check.problems(["Будет +8, сухо"], allowed_numbers=["8"]) == []
    assert "invented_item" in check.problems(["Добавь пальто"], allowed_words=["джинсы"])
    assert check.problems(["Джинсы со свитером"], allowed_words=["джинсы", "свитер"]) == []
    assert check.problems(["Образ на утренник к сыну"]) == []  # её образ на детский праздник


def _wi(i: int, group: str, cat: str, **kw: Any) -> WardrobeItem:
    return WardrobeItem(
        id=i,
        user_id=1,
        source_type=WardrobeSourceType.OWN,
        original_photo_key="k",
        group_key=group,
        category_key=cat,
        **kw,
    )


def test_outfit_anchor_and_exclusions_and_default_unchanged() -> None:
    items = [
        _wi(1, "TOPS", "TOPS_TOPS"),
        _wi(2, "TOPS", "TOPS_TOPS"),
        _wi(3, "BOTTOMS", "BOTTOMS_JEANS"),
        _wi(4, "OUTERWEAR", "OUTERWEAR_COATS"),
    ]
    base = outfit_service.generate(items, None, count=3, seed=7)
    again = outfit_service.generate(
        items, None, count=3, seed=7, anchors=(), exclude_ids=frozenset(), formality=None
    )
    assert [o.item_ids for o in base] == [o.item_ids for o in again]  # побайтно прежнее

    anchored = outfit_service.generate(items, None, count=3, seed=7, anchors=(items[1],))
    assert anchored and all(2 in o.item_ids for o in anchored)
    no_outer = outfit_service.generate(
        items, None, count=3, seed=7, exclude_slots=frozenset({outfit_service.LookSlot.OUTERWEAR})
    )
    assert no_outer and all(4 not in o.item_ids for o in no_outer)

    # Сверка 25.10: со «Сегодня» якоря — весь образ. «Без пальто» и «Чем заменить …» сильнее якоря.
    today = (items[0], items[2], items[3])
    no_outer_today = outfit_service.generate(
        items,
        None,
        count=3,
        seed=7,
        anchors=today,
        exclude_slots=frozenset({outfit_service.LookSlot.OUTERWEAR}),
    )
    assert no_outer_today and all(4 not in o.item_ids for o in no_outer_today)
    swap_top = outfit_service.generate(
        items, None, count=3, seed=7, anchors=today, exclude_ids=frozenset({1})
    )
    assert swap_top and all(1 not in o.item_ids for o in swap_top)


async def test_dressier_from_today_does_not_pin_the_whole_look(sm: SM, redis: Any) -> None:
    """«Наряднее» к образу дня: при всех слотах-якорях подборщику нечего было менять (25.10)."""
    uid = await _user(sm, "+79990440031")
    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.OWN,
                original_photo_key=f"w/{uid}/top2.jpg",
                group_key="TOPS",
                category_key="TOPS_TOPS",
                title="Вторая блузка",
            )
        )
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        items = await wardrobe_service.list_items(s, user_id=uid)
        top = next(wi for wi in items if wi.group_key == "TOPS")
        jeans = next(wi for wi in items if wi.group_key == "BOTTOMS")
        pair = (top.id, jeans.id)
        ask = compose.Ask(shift="dressier", own_only=True, anchor_ids=pair, whole_look=True)
        whole = await compose.compose(s, user, ask, c=None, lens=None, seed=3)
        ask = compose.Ask(shift="dressier", own_only=True, anchor_ids=(top.id,))
        single = await compose.compose(s, user, ask, c=None, lens=None, seed=3)
        # «Моя блузка и джинсы в офис»: названные ею вещи остаются, повод их не стирает (26.10).
        ask = compose.Ask(occasion="office", own_only=True, anchor_ids=pair)
        named = await compose.compose(s, user, ask, c=None, lens=None, seed=3)

    def ids(look: compose.ComposedLook) -> set[int]:
        return {m.wid for m in look.members if m.wid is not None}

    assert len(whole.looks) == 2 and not all(top.id in ids(lk) for lk in whole.looks)
    assert single.looks and all(top.id in ids(lk) for lk in single.looks)
    assert named.looks and all({top.id, jeans.id} <= ids(lk) for lk in named.looks)


def test_usage_counts_cached_prompt_at_its_price() -> None:
    """Кэш системного промпта платный: запись ×1,25, чтение ×0,1 — иначе «Деньги» и потолок eval
    занижали бы траты."""
    from app.services.stylist.provider import _usage

    assert _usage({"usage": {"input_tokens": 100, "output_tokens": 20}}) == (100, 20)
    assert _usage(
        {
            "usage": {
                "input_tokens": 100,
                "cache_creation_input_tokens": 2000,
                "cache_read_input_tokens": 0,
                "output_tokens": 20,
            }
        }
    ) == (2600, 20)
    assert _usage(
        {"usage": {"input_tokens": 100, "cache_read_input_tokens": 2000, "output_tokens": 20}}
    ) == (300, 20)
    assert _usage({}) == (None, None)


def test_strict_tools_send_no_limits_and_code_keeps_them() -> None:
    """Строгий режим Anthropic не принимает maxItems/maxLength/minimum (400 на живом eval 22.10):
    на провод уходит схема без них, пределы держит `clip` после ответа."""
    banned = set(prompt._WIRE_DROP)

    def keys(x: object) -> set[str]:
        if isinstance(x, dict):
            return set(x) | set().union(*(keys(v) for v in x.values()))
        if isinstance(x, list):
            return set().union(*(keys(v) for v in x)) if x else set()
        return set()

    for tool in prompt.TOOLS + prompt.PHOTO_TOOLS:
        assert tool["strict"] is True
        assert not keys(tool["input_schema"]) & banned, tool["name"]
    looks_wanted = prompt.TOOLS[0]["input_schema"]["properties"]["looks_wanted"]
    assert looks_wanted["description"] == "от 1 до 3"

    route = prompt.clip(
        prompt.ROUTE_SCHEMA, {"looks_wanted": 7, "anchor_refs": ["a", "b", "c"], "occasion": None}
    )
    assert route == {"looks_wanted": 3, "anchor_refs": ["a", "b"], "occasion": None}
    long = "Платье с пальто к выставке. " + "Сверху шарф, если ветрено. " * 20
    written = prompt.clip(
        prompt.WRITE_SCHEMA,
        {"bubbles": [long] * 5, "shop_line": {"look": "L1", "text": "к пальто " * 20}},
    )
    assert len(written["bubbles"]) == 3
    assert all(len(b) <= prompt.MAX_BUBBLE and b.endswith(".") for b in written["bubbles"])
    assert len(written["shop_line"]["text"]) <= prompt.MAX_SHOP_LINE


def test_each_step_forces_its_own_tool() -> None:
    """На `auto` модель думала весь предел или звала чужой инструмент (eval 22.10)."""
    body = prompt.request("m", [], tool=prompt.WRITE_TOOL, max_tokens=300, user_hash="u")
    assert body["tool_choice"] == {
        "type": "tool",
        "name": prompt.WRITE_TOOL,
        "disable_parallel_tool_use": True,
    }
    assert [t["name"] for t in body["tools"]] == [t["name"] for t in prompt.TOOLS]
    photo = prompt.photo_request("m", b"x", "image/jpeg", max_tokens=100, user_hash="u")
    assert photo["tool_choice"]["name"] == prompt.PHOTO_TOOL


def test_retry_note_names_the_problem_in_words() -> None:
    """Второй заход получает «что не так» словами: код `invented_item` модель не понимала."""
    note = check.retry_note(["invented_item"], ["К пальто подойдёт блузка."], ["блузка"])
    assert "пальто" in note and "invented_item" not in note
    assert check.retry_note([], [], []) == "ответ был пустым"


def test_memory_drops_body_parts_but_keeps_sleeves_and_leather() -> None:
    kept = check.clean_memory_sentences(
        ["Стесняется своих рук.", "Любит длинные рукава.", "Любит кожу и зелёный."]
    )
    assert kept == ["Любит длинные рукава.", "Любит кожу и зелёный."]


def test_items_she_named_herself_are_not_invented() -> None:
    allowed = check.asked_items("С чем носить пальто?")
    assert allowed == ["пальто"]
    found = check.problems(["Пальто в Шкафу пока нет."], allowed_words=allowed)
    assert "invented_item" not in found


def test_check_false_positives_found_by_live_eval() -> None:
    """Eval 22.10: «рубашка» ловилась как рубли, «дополнит» как тело, «ты выбрала» как голос Нити —
    почти каждый ответ про рубашку уходил в готовый текст."""
    allowed = ["рубашка", "сумка", "палитра"]
    assert check.problems(["Белая рубашка с ботинками."], allowed_words=allowed + ["ботинки"]) == []
    assert check.problems(["Сумка дополнит образ."], allowed_words=allowed) == []
    assert check.problems(["Палитра, которую ты выбрала."], allowed_words=allowed) == []
    assert "forbidden" in check.problems(["Это двести рублей."])
    assert "body" in check.problems(["Это платье полнит."])
    assert "past_self" in check.problems(["Подобрала два образа."])


def test_retry_goes_as_a_separate_block_she_never_sees() -> None:
    assert prompt.retry_block(None) == ""
    block = prompt.retry_block("прошедшее время о себе («Подобрала»)")
    assert block.startswith("\n<recheck>") and "не упоминай" in block


def test_memory_drops_other_people_and_reasoning() -> None:
    kept = check.clean_memory_sentences(
        ["Муж любит красное.", "Пока мало данных о вкусе.", "пока не указано", "Любит зелёный."]
    )
    assert kept == ["Любит зелёный."]


def test_item_words_are_matched_by_ending_not_first_five_letters() -> None:
    """tester M-1, 22.10: «сумку», «юбку», «шарфом» не узнавались как вещи, а «комбинировать» —
    узнавалось (основа «комби» = «комбинезон»). «Идеально» — не тело."""
    assert check.problems(["Добавь сумку."], allowed_words=["брюки"]) == ["invented_item"]
    assert check.problems(["Добавь сумку и юбку."], allowed_words=["сумка", "юбка"]) == []
    assert check.problems(["С шарфом и ботинок не надо."], allowed_words=["шарф", "ботинки"]) == []
    assert check.problems(["Идеально, можно комбинировать."]) == []


async def test_reactions_and_occasion_reach_the_model_and_the_shelf(sm: SM, redis: Any) -> None:
    """Сверка 25.10, волна 4 п. 2–3: «Не очень» с причиной уходит модели блоком <reactions>, повод
    из разбора остаётся в задаче (заголовок образа на полке, нарядность, память)."""
    from app.services.stylist import memory as stylist_memory
    from app.services.stylist import reactions

    await _catalog(sm)
    uid = await _user(sm, "+79990440041")
    office = {**ROUTE_OK, "occasion": "office"}
    prov = FakeProvider(route_question=office, write_answer=WRITE_OK)
    first = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть в офис?"), prov)
    assert (first.payload or {})["ask"]["occasion"] == "office"
    async with sm() as s, s.begin():
        await reactions.meh(s, user_id=uid, answer_id=first.id, n=0, reasons=["too_bold"])
        await stylist_memory.refresh_facts(s, uid)

    prov2 = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    await _run(sm, redis, await _ask(sm, redis, uid, text="А на завтра?"), prov2)
    sent = json.dumps(prov2.bodies[0], ensure_ascii=False)
    assert "<reactions>" in sent and "не очень (слишком смело)" in sent

    block = stylist_memory.reactions_block(
        {"likes": [{"look": "свитер + джинсы"}], "mehs": [{"look": "платье", "reasons": ["x"]}]}
    )
    assert "нравится: свитер + джинсы" in block and "не очень: платье" in block
    assert stylist_memory.reactions_block({}) == ""
