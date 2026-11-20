"""Мудборд v4 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 2) и прежние ручки волны 5.

Замысел и его структура, тексты беседы, провайдер OpenAI на подменённом транспорте (тело вызова,
повтор, расход по `usage`), сборка тройкой воркером на записывающей заглушке (её фото и согласие,
негодное фото, 2 из 3, дорисовка, сбой без счёта), лимит по окнам, «Вернуть прежний», «Сбросить» и
удаление аккаунта без хвостов в хранилище, картинка шеринга, жалобы и CRM. Сеть закрыта
conftest'ом — живых вызовов здесь нет.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_analytics_v2 import _prod_settings
from test_style_v4 import P01

from app.api import style as style_api
from app.api.deps import get_mood_build_enqueuer
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.admin_audit_log import AdminAuditLog
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import AdminAuditAction
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import MoodBuild, MoodReport, StyleProfile
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import (
    account_service,
    analytics,
    entitlements,
    money_monthly,
    presence,
    push_copy,
    push_service,
)
from app.services.mood import builds as mood_builds
from app.services.mood import consts as mood_consts
from app.services.mood import plan as mood_plan
from app.services.mood import share as mood_share
from app.services.mood.provider import (
    BoardResult,
    ImageError,
    OpenAIBoardsProvider,
    Photo,
    PlanResult,
    Spend,
    StubProvider,
    Turn,
    make_provider,
    normalize_image,
    spend_of,
)
from app.services.storage import MemoryStorageProvider
from app.workers import mood as mood_worker

SM = async_sessionmaker[AsyncSession]
#: Расход заглушки: замысел 11 000 мкд, картинка 8 500 (текст) + 71 500 (рисунок).
PLAN_SPEND = Spend(text_in=1000, text_out=200)
DRAW_SPEND = Spend(
    text_in=2000, text_cached=1000, text_out=100, image_text_in=500, image_in=3000, image_out=1500
)
TRIPLE_USD = 11_000 + 3 * 80_000


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _png(size: tuple[int, int] = (64, 96), color: tuple[int, int, int] = (200, 120, 140)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "mood_collage_enabled", True)
    monkeypatch.setattr(s, "mood_image_provider", "stub")


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
def queued(api: httpx.AsyncClient) -> list[int]:
    got: list[int] = []

    async def _enqueue(build_id: int) -> None:
        got.append(build_id)

    app.dependency_overrides[get_mood_build_enqueuer] = lambda: _enqueue
    return got


@pytest.fixture
def ops_sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    got: list[dict[str, Any]] = []

    async def _send(*_a: object, **kw: Any) -> int:
        got.append(kw)
        return 1

    monkeypatch.setattr(style_api.ops_notify, "send", _send)
    monkeypatch.setattr(mood_worker.ops_notify, "send", _send)
    return got


async def _user(
    sm: SM,
    phone: str,
    *,
    consent: bool = True,
    face: bool | None = None,
    photo: str | None = None,
    moderator: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            city="Казань",
            trans_border_consent=consent,
            # Волна 7 (M1): выдача цели требует базового согласия — у пользователей оно есть.
            consent_given_at=datetime.now(UTC),
            consent_version=get_settings().consent_version,
            mood_face_consent=face,
            tryon_model_key=photo,
            is_moderator=moderator,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _profile(
    sm: SM, uid: int, *, photos: dict[str, str] | None = None, v4: bool = True
) -> None:
    async with sm() as s, s.begin():
        s.add(
            StyleProfile(
                user_id=uid,
                answers={"v4": P01} if v4 else {"status": {"1": "me"}},
                words=["нежно", "смело", "легко"],
                palette=[{"hex": "#E8C4C4", "name": "пудра"}],
                mood_photos=photos,
                completed_at=datetime.now(UTC),
                answers_rev=1,
            )
        )


async def _photos(mem: MemoryStorageProvider, uid: int, slots: Sequence[str]) -> dict[str, str]:
    keys = {}
    for i, slot in enumerate(slots):
        key = f"mood4/{uid}/{slot}.jpg"
        out = io.BytesIO()
        Image.new("RGB", (2000 + i, 3000), (180, 150, 140)).save(out, format="JPEG")
        await mem.put(key, out.getvalue(), "image/jpeg")
        keys[slot] = key
    return keys


async def _no_sleep(_sec: float) -> None:
    return None


def _ctx(sm: SM, redis: Redis, storage: MemoryStorageProvider, provider: Any) -> dict[str, Any]:
    return {
        "sm": sm,
        "app_redis": redis,
        "storage": storage,
        "mood_provider": provider,
        "sleep": _no_sleep,
    }


async def _start(api: httpx.AsyncClient, uid: int, *, trigger: str = "first", **kw: Any) -> Any:
    body = {"req_id": kw.pop("req_id", uuid.uuid4().hex[:16]), "trigger": trigger, **kw}
    return await api.post("/style/collage", json=body, headers=_auth(uid))


async def _build(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    storage: MemoryStorageProvider,
    uid: int,
    provider: Any = None,
    *,
    trigger: str = "first",
    **kw: Any,
) -> dict[str, Any]:
    r = await _start(api, uid, trigger=trigger, **kw)
    assert r.status_code == 202, r.text
    build_id = r.json()["build_id"]
    await mood_worker.run_mood_build(_ctx(sm, redis, storage, provider or Recording()), build_id)
    got = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert got["collage"]["build_id"] == build_id
    return dict(got)


def _n_of(turns: Sequence[Turn]) -> int:
    return int(turns[-1].text.removeprefix("Нарисуй мудборд ").split(".")[0])


class Recording:
    """Заглушка с расходом и id ответов: запоминает вызовы, бросает ошибки по номеру мудборда,
    может пометить её фото негодным и вызвать хук между шагами."""

    def __init__(
        self,
        *,
        plan_error: ImageError | None = None,
        draw_errors: dict[int, list[ImageError]] | None = None,
        verdicts: dict[str, str] | None = None,
        on_plan: Any = None,
    ) -> None:
        self.inner = StubProvider()
        self.name = "openai"
        self.model = mood_consts.TEXT_MODEL
        self.plans: list[tuple[list[Photo], list[Turn]]] = []
        self.draws: list[tuple[int, list[Photo], list[Turn]]] = []
        self.plan_error = plan_error
        self.draw_errors = {k: list(v) for k, v in (draw_errors or {}).items()}
        self.verdicts = verdicts or {}
        self.on_plan = on_plan

    async def plan(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> PlanResult:
        self.plans.append((list(photos), list(turns)))
        if self.on_plan is not None:
            await self.on_plan()
        if self.plan_error is not None:
            raise self.plan_error
        got = await self.inner.plan(photos, turns)
        plan = dict(got.plan)
        plan["photos"] = {
            **plan["photos"],
            **{k: v for k, v in self.verdicts.items() if k in plan["photos"]},
        }
        return PlanResult(plan=plan, spend=PLAN_SPEND, model=self.model, response_id="resp-plan")

    async def draw(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> BoardResult:
        n = _n_of(turns)
        self.draws.append((n, list(photos), list(turns)))
        errs = self.draw_errors.get(n)
        if errs:
            raise errs.pop(0)
        got = await self.inner.draw(photos, turns)
        return BoardResult(
            image=got.image,
            spend=DRAW_SPEND,
            model=mood_consts.IMAGE_MODEL,
            response_id=f"resp-{n}-{len(self.draws)}",
        )


# ── замысел и тексты беседы ───────────────────────────────────────────────────────────────────


def _raw_plan(n: int = 3, **over: Any) -> dict[str, Any]:
    item = {
        "category": "BOTTOMS_SKIRTS",
        "color": "PINK",
        "length": "SHORT",
        "fit": None,
        "silhouette": "A_LINE",
        "material": None,
        "print": None,
    }
    board = {
        "title": "  Розовое   шампанское ",
        "line": "Ночь, блеск и смех.",
        "palette": ["пудровый", "серебро"],
        "looks": [{"items": [item, {**item, "category": "SHOES", "color": "PINK"}]}] * 3,
    }
    return {"plan": "1. …\n2. …\n3. …", "boards": [board] * n, "photos": [], **over}


def test_plan_schema_is_strict_and_closed() -> None:
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert sorted(node["required"]) == sorted(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(mood_plan.SCHEMA)
    assert mood_plan.TOOL["strict"] is True and mood_plan.TOOL["parameters"] is mood_plan.SCHEMA
    assert "BOTTOMS_SKIRTS" in mood_plan.CATEGORIES and "KIDS_TOPS" not in mood_plan.CATEGORIES
    assert "FOOTWEAR_HOME" not in mood_plan.CATEGORIES


def test_plan_parse_keeps_catalog_words_only() -> None:
    plan = mood_plan.parse(
        _raw_plan(photos=[{"slot": "face1", "verdict": "ok"}]), ["face1", "body"]
    )
    assert len(plan["boards"]) == 3 and plan["boards"][0]["title"] == "Розовое шампанское"
    items = plan["boards"][0]["looks"][0]["items"]
    # «SHOES» не атомик каталога — вещь отброшена, остальное на месте.
    assert items == [
        {
            "category": "BOTTOMS_SKIRTS",
            "group": "BOTTOMS",
            "color": "PINK",
            "length": "SHORT",
            "fit": None,
            "silhouette": "A_LINE",
            "material": None,
            "print": None,
        }
    ]
    # Фото без вердикта — `unclear`: в рисование не идёт.
    assert plan["photos"] == {"face1": "ok", "body": "unclear"}
    assert mood_plan.good_slots(plan) == ["face1"]
    assert mood_plan.titles(plan) == ["Розовое шампанское"] * 3
    with pytest.raises(mood_plan.PlanError):
        mood_plan.parse(_raw_plan(2), [])
    with pytest.raises(mood_plan.PlanError):
        mood_plan.parse(_raw_plan(plan=""), [])


def test_conversation_texts_follow_test_4() -> None:
    first = mood_plan.request_text(P01, ["face1", "face2", "body"])
    assert "какие три мудборда мне сделать" in first and "Пока ничего не рисуй" in first
    assert "1 — лицо прямо; 2 — лицо в повороте; 3 — фигура в полный рост" in first
    assert "photos — по каждому моему фото" in first and "Ответь вызовом save_plan" in first
    bare = mood_plan.request_text(P01, [])
    assert "photos — пустой список" in bare and "Своих фото я не даю" in bare

    again = mood_plan.try_request_text(P01)
    assert "три неожиданных стилевых направления" in again
    assert "Пока ничего не рисуй" in again and "сгенерируй первый" not in again

    cmd = mood_plan.draw_text(P01, 2)
    assert cmd.startswith("Нарисуй мудборд 2. Соблюдай мои границы")
    assert "каблук только низкий и устойчивый" in cmd and "юбки только мини" in cmd

    turns = mood_worker.conversation(P01, ["body"], "прежний замысел")
    assert [t.role for t in turns] == ["user", "assistant", "user"]
    assert turns[1].text == "прежний замысел"


# ── провайдер OpenAI на подменённом транспорте ────────────────────────────────────────────────

_USAGE = {
    "usage": {
        "input_tokens": 8458,
        "input_tokens_details": {"cached_tokens": 5504},
        "output_tokens": 372,
    },
    "tool_usage": {
        "image_gen": {
            "input_tokens": 5849,
            "input_tokens_details": {"image_tokens": 3360, "text_tokens": 2489},
            "output_tokens": 1510,
        }
    },
}


def _openai(handler: Any, settings: Settings | None = None) -> OpenAIBoardsProvider:
    s = (settings or get_settings()).model_copy(
        update={"openai_api_key": "sk-test-0123456789", "openai_base_url": "https://oa.test"}
    )

    def factory(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout)

    return OpenAIBoardsProvider(s, client_factory=factory, sleep=_no_sleep)


def _plan_body() -> dict[str, Any]:
    raw = _raw_plan(photos=[{"slot": "face1", "verdict": "ok"}])
    return {
        "id": "resp_plan",
        "status": "completed",
        "output": [{"type": "function_call", "name": "save_plan", "arguments": json.dumps(raw)}],
        "usage": {"input_tokens": 5753, "output_tokens": 725},
    }


def _draw_body(image: bytes) -> dict[str, Any]:
    return {
        "id": "resp_draw",
        "status": "completed",
        "output": [{"type": "image_generation_call", "result": base64.b64encode(image).decode()}],
        **_USAGE,
    }


async def test_openai_plan_and_draw_send_whole_conversation_without_store() -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body)
        assert req.url == "https://oa.test/v1/responses"
        assert req.headers["authorization"] == "Bearer sk-test-0123456789"
        if body["tool_choice"] == {"type": "image_generation"}:
            return httpx.Response(200, json=_draw_body(_png((40, 50))))
        return httpx.Response(200, json=_plan_body())

    p = _openai(handler)
    photos = [Photo("face1", b"\xff\xd8jpeg")]
    planned = await p.plan(photos, [Turn("user", "текст 1")])
    assert planned.plan["photos"] == {"face1": "ok"} and planned.response_id == "resp_plan"
    assert planned.spend.usd_micro == 5753 * 5 + 725 * 30

    turns = [
        Turn("user", "текст 1"),
        Turn("assistant", "замысел"),
        Turn("user", "Нарисуй мудборд 1."),
    ]
    drawn = await p.draw(photos, turns)
    assert drawn.image[:8] == b"\x89PNG\r\n\x1a\n" and drawn.model == mood_consts.IMAGE_MODEL

    plan_body, draw_body = seen
    assert plan_body["store"] is False and plan_body["model"] == mood_consts.TEXT_MODEL
    # Один список инструментов у замысла и картинок — общее начало запроса, общий кэш.
    assert plan_body["tools"] == draw_body["tools"] and plan_body["tools"][0]["name"] == "save_plan"
    assert plan_body["tool_choice"] == {"type": "function", "name": "save_plan"}
    first = plan_body["input"][0]["content"]
    assert first[0]["type"] == "input_image" and first[0]["image_url"].startswith(
        "data:image/jpeg;base64,"
    )
    assert first[-1] == {"type": "input_text", "text": "текст 1"}
    assert draw_body["store"] is False
    assert draw_body["tools"][1] == {
        "type": "image_generation",
        "model": mood_consts.IMAGE_MODEL,
        "size": "1024x1280",
        "quality": "high",
    }
    assert draw_body["tool_choice"] == {"type": "image_generation"}
    assert [m["role"] for m in draw_body["input"]] == ["user", "assistant", "user"]
    assert draw_body["input"][1]["content"] == [{"type": "output_text", "text": "замысел"}]
    # Фото — только в первой реплике.
    assert all(c["type"] != "input_image" for c in draw_body["input"][2]["content"])


def test_spend_follows_usage_and_tool_usage() -> None:
    sp = spend_of(_USAGE)
    assert (sp.text_in, sp.text_cached, sp.text_out) == (8458, 5504, 372)
    assert (sp.image_text_in, sp.image_in, sp.image_out) == (2489, 3360, 1510)
    expected = (8458 - 5504) * 5 + 5504 * 0.5 + 372 * 30 + 2489 * 5 + 3360 * 8 + 1510 * 30
    assert sp.usd_micro == round(expected)
    assert spend_of({}) == Spend() and spend_of({"usage": "мусор"}) == Spend()


@pytest.mark.parametrize(
    ("responses", "reason", "charged"),
    [
        ([500, 502], "http_502", False),
        ([401], "auth", False),
        ([(429, "insufficient_quota")], "credits", False),
        ([429], "busy", False),
        ([(400, "moderation_blocked")], "refused", False),
        ([422], "http_422", False),
    ],
)
async def test_openai_errors(responses: list[Any], reason: str, charged: bool) -> None:
    queue = list(responses)

    def handler(_req: httpx.Request) -> httpx.Response:
        code, text = (queue.pop(0), "") if isinstance(queue[0], int) else queue.pop(0)
        return httpx.Response(code, text=text)

    with pytest.raises(ImageError) as exc:
        await _openai(handler).draw([], [Turn("user", "Нарисуй мудборд 1.")])
    assert (exc.value.reason, exc.value.charged) == (reason, charged)


async def test_openai_retries_5xx_once_and_charges_bad_answers() -> None:
    calls = 0

    def flaky(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503) if calls == 1 else httpx.Response(200, json=_plan_body())

    got = await _openai(flaky).plan([], [Turn("user", "т")])
    assert calls == 2 and got.plan["boards"]

    def timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ImageError) as exc:
        await _openai(timeout).draw([], [Turn("user", "Нарисуй мудборд 1.")])
    assert (exc.value.reason, exc.value.charged) == ("timeout", True)

    def no_image(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"output": [{"type": "message"}], **_USAGE})

    with pytest.raises(ImageError) as exc:
        await _openai(no_image).draw([], [Turn("user", "Нарисуй мудборд 1.")])
    assert (exc.value.reason, exc.value.charged) == ("no_image", True)
    assert exc.value.spend.image_out == 1510  # деньги ушли — расход известен

    def junk(_req: httpx.Request) -> httpx.Response:
        body = _plan_body()
        body["output"][0]["arguments"] = '{"plan": "x", "boards": []}'
        return httpx.Response(200, json=body)

    with pytest.raises(ImageError) as exc:
        await _openai(junk).plan([], [Turn("user", "т")])
    assert (exc.value.reason, exc.value.charged) == ("plan_bad", True)

    def refusal(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"output": [{"type": "message", "content": [{"type": "refusal"}]}]}
        )

    with pytest.raises(ImageError) as exc:
        await _openai(refusal).plan([], [Turn("user", "т")])
    assert exc.value.reason == "refused"


def test_make_provider_and_normalize() -> None:
    s = get_settings()
    off = s.model_copy(update={"mood_image_provider": "off"})
    no_key = s.model_copy(update={"mood_image_provider": "openai", "openai_api_key": ""})
    oa = s.model_copy(update={"mood_image_provider": "openai", "openai_api_key": "sk-x"})
    assert make_provider(off) is None and make_provider(no_key) is None
    assert isinstance(make_provider(oa), OpenAIBoardsProvider)
    assert isinstance(
        make_provider(s.model_copy(update={"mood_image_provider": "stub"})), StubProvider
    )

    jpeg, w, h = normalize_image(_png((30, 45)))
    assert (w, h) == (30, 45) and jpeg[:2] == b"\xff\xd8"
    with pytest.raises(ImageError) as exc:
        normalize_image(b"<html>not an image</html>")
    assert exc.value.reason == "bad_image" and exc.value.charged is True


def test_prod_guard_names_missing_key_without_crashing() -> None:
    ok = _prod_settings(
        mood_collage_enabled=True, mood_image_provider="openai", openai_api_key="sk-live-x"
    )
    assert ok.mood_problems == ()
    no_key = _prod_settings(
        mood_collage_enabled=True, mood_image_provider="openai", openai_api_key=""
    )
    assert any("OPENAI_API_KEY" in p for p in no_key.mood_problems)
    stub = _prod_settings(mood_collage_enabled=True, mood_image_provider="stub")
    assert any("stub" in p for p in stub.mood_problems)
    off_flag = _prod_settings(mood_collage_enabled=False, mood_image_provider="off")
    assert off_flag.mood_problems == ()
    assert isinstance(ok, Settings)


def test_literal_env_typo_does_not_crash_start() -> None:
    """Гейт 26.10, прод M-2: регистр прощается, опечатка — запасное значение и причина в гарде.
    Прежний `higgsfield` после v4 — тоже «опечатка»: сборка выключена, пока env не поправят."""
    case = _prod_settings(
        mood_collage_enabled=True,
        mood_image_provider=" OpenAI ",
        openai_api_key="sk-live-x",
        stylist_provider="ANTHROPIC",
        shop_profile_v2="Shadow",
    )
    assert (case.mood_image_provider, case.stylist_provider, case.shop_profile_v2) == (
        "openai",
        "anthropic",
        "shadow",
    )
    typo = _prod_settings(
        mood_collage_enabled=True,
        mood_image_provider="higgsfield",
        stylist_provider="antropic",
        shop_profile_v2="yes",
    )
    assert (typo.mood_image_provider, typo.stylist_provider, typo.shop_profile_v2) == (
        "off",
        "stub",
        "on",
    )
    assert any("'off'" in p for p in typo.mood_problems)
    # В строку `swap.startup` — по одной на опечатку, у чистого набора — ни одной.
    assert case.literal_problems == () and len(typo.literal_problems) == 3


# ── ручки и лимит ─────────────────────────────────────────────────────────────────────────────


async def test_collage_routes_hidden_when_flag_off(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79000005001")
    monkeypatch.setattr(get_settings(), "mood_collage_enabled", False)
    assert (await api.get("/style/collage", headers=_auth(uid))).status_code == 404
    assert (await _start(api, uid)).status_code == 404


async def test_start_without_provider_is_unavailable(
    api: httpx.AsyncClient, sm: SM, queued: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79000005002")
    await _profile(sm, uid)
    monkeypatch.setattr(get_settings(), "mood_image_provider", "off")
    r = await _start(api, uid)
    assert (r.status_code, r.json()["error"]) == (503, "mood_unavailable")
    assert queued == []


async def test_start_is_idempotent_and_one_live_build(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79000005003")
    r = await _start(api, uid)
    assert (r.status_code, r.json()["error"]) == (409, "style_nothing_to_build")
    await _profile(sm, uid)

    r1 = await _start(api, uid, req_id="same-req-0001")
    assert r1.status_code == 202, r1.text
    first = r1.json()
    assert first["status"] == "queued" and first["ai"] is True and first["boards"] == []
    r2 = await _start(api, uid, req_id="same-req-0001")
    assert (r2.status_code, r2.json()["build_id"]) == (200, first["build_id"])
    assert queued == [first["build_id"]]

    busy = await _start(api, uid)
    assert busy.status_code == 409
    assert busy.json()["error"] == "mood_build_busy"
    assert busy.json()["details"]["build_id"] == first["build_id"]
    # Живая сборка занимает место в лимите: два устройства его не пробьют (5.3).
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["gen_left"] == 1 and state["face_consent"] is None


async def test_enqueue_failure_fails_build_without_spending(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79000005004")
    await _profile(sm, uid)

    async def _down(_build_id: int) -> None:
        raise ConnectionError("valkey down")

    app.dependency_overrides[get_mood_build_enqueuer] = lambda: _down
    r = await _start(api, uid)
    assert r.status_code == 202
    assert (r.json()["status"], r.json()["error"]) == ("failed", "enqueue")
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["gen_left"] == 2 and state["collage"]["status"] == "failed"


async def test_free_limit_counts_only_done_builds(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Здесь — лимит тарифа по окнам; суточный потолок человека (2 тройки) — в test_mood_money.
    monkeypatch.setattr(mood_consts, "BUILDS_PER_USER_DAY", 9)
    uid = await _user(sm, "+79000005005")
    await _profile(sm, uid)
    # Сбой у провайдера лимит не тратит (5.4).
    failed = await _build(
        api, sm, redis, mem_storage, uid, Recording(plan_error=ImageError("http_500"))
    )
    assert failed["collage"]["status"] == "failed" and failed["gen_left"] == 2

    for trigger in ("first", "meh"):  # первая тройка и одна пересборка (D-189)
        extra = {"reason": "colors"} if trigger == "meh" else {}
        got = await _build(api, sm, redis, mem_storage, uid, trigger=trigger, **extra)
        assert got["collage"]["status"] == "done"
    assert got["gen_left"] == 0 and got["gen_next_at"] is not None

    r = await _start(api, uid, trigger="rebuild")
    assert r.status_code == 429
    body = r.json()
    assert body["error"] == "mood_gen_limit" and body["details"]["gen_next_at"]
    async with sm() as s:
        keys = list(
            await s.scalars(
                select(FeatureUsage.period_key).where(
                    FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_build"
                )
            )
        )
    # Первая тройка — грант входа номера, вторая — пересборка в окне 90 дней (шаг 5.2).
    assert sorted(keys) == ["entry", "r90-0"]

    # Новое окно открывается через 90 дней от первой регистрации номера (шаг 5.2): начало окна —
    # в маркере номера, без соли — дата регистрации аккаунта.
    from app.models.new_accent import FreeGrant

    back = datetime.now(UTC) - timedelta(days=91)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(created_at=back))
        for row in await s.scalars(select(FreeGrant)):
            if "mood_anchor" in (row.granted or {}):
                row.granted = {**row.granted, "mood_anchor": back.isoformat()}
    assert (await _start(api, uid, trigger="rebuild")).status_code == 202


async def test_daily_service_cap_closes_builds(
    api: httpx.AsyncClient, sm: SM, redis: Redis, queued: list[int]
) -> None:
    uid = await _user(sm, "+79000005006")
    await _profile(sm, uid)
    cap = mood_consts.USD_PER_DAY * 1_000_000
    await redis.set(mood_builds.usd_day_key(), cap)
    r = await _start(api, uid)
    assert (r.status_code, r.json()["error"]) == (503, "mood_unavailable")
    assert queued == []


async def test_demo_account_has_own_daily_cap_and_no_photo(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phone = "+79000005007"
    s = get_settings()
    monkeypatch.setattr(s, "demo_login_phone", phone)
    monkeypatch.setattr(mood_consts, "DEMO_PER_DAY", 1)
    uid = await _user(sm, phone, face=True)
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["face1", "body"]))
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert got["collage"]["face"] is False
    assert rec.plans[0][0] == [] and all(d[1] == [] for d in rec.draws)
    r = await _start(api, uid, trigger="rebuild")
    assert r.status_code == 429

    consent = await api.post(
        "/users/me/mood-face-consent", json={"granted": True, "only_me": True}, headers=_auth(uid)
    )
    assert consent.status_code == 403


# ── воркер: тройка ────────────────────────────────────────────────────────────────────────────


async def test_worker_builds_triple_and_keeps_two(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Тут важна чистка старых файлов, а не лимит тарифа: нужны три сборки подряд.
    monkeypatch.setattr(mood_consts, "BUILDS_PER_USER_DAY", 9)
    monkeypatch.setitem(
        entitlements.LIMITS,
        "free",
        dataclasses.replace(entitlements.LIMITS["free"], mood_builds_per_window=3),
    )
    sent: list[dict[str, Any]] = []

    async def _ws(_uid: int, msg: dict[str, Any]) -> None:
        sent.append(msg)

    monkeypatch.setattr(mood_worker.manager, "send_to_user", _ws)
    uid = await _user(sm, "+79000005010")
    await _profile(sm, uid)
    rec = Recording()
    first = await _build(api, sm, redis, mem_storage, uid, rec)
    c = first["collage"]
    assert (c["status"], c["face"], c["face_skip"], c["has_prev"]) == ("done", False, None, False)
    assert [b["n"] for b in c["boards"]] == [1, 2, 3]
    assert all(
        b["status"] == "done" and b["image_url"].startswith("memory://mood/") for b in c["boards"]
    )
    assert [b["title"] for b in c["boards"]] == ["Утро у моря", "Город вечером", "Выходной"]
    assert c["image_url"] == c["boards"][0]["image_url"]
    assert (c["boards"][0]["width"], c["boards"][0]["height"]) == (1024, 1280)
    # Сокет: названия трёх, потом каждый готовый мудборд, потом итог.
    kinds = [m["type"] for m in sent]
    assert kinds[0] == "mood:plan" and kinds[-1] == "mood:ready"
    assert sorted(m["n"] for m in sent if m["type"] == "mood:board") == [1, 2, 3]
    assert sent[0]["titles"] == ["Утро у моря", "Город вечером", "Выходной"]
    # Беседа: текст 1 → замысел → «Нарисуй мудборд N.» с её границами.
    _, plan_turns = rec.plans[0]
    assert len(plan_turns) == 1 and "Своих фото я не даю" in plan_turns[0].text
    for n, photos, turns in rec.draws:
        assert photos == [] and [t.role for t in turns] == ["user", "assistant", "user"]
        assert turns[-1].text.startswith(f"Нарисуй мудборд {n}. Соблюдай мои границы")

    second = await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    third = await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    assert second["collage"]["has_prev"] and third["collage"]["has_prev"]
    mood_keys = sorted(k for k in mem_storage.store if k.startswith("mood/"))
    assert len(mood_keys) == 6  # текущая и прежняя тройки, позапрошлая удалена (4.2)

    async with sm() as s:
        profile = await s.get(StyleProfile, uid)
        builds = list(
            await s.scalars(
                select(MoodBuild).where(MoodBuild.user_id == uid).order_by(MoodBuild.id)
            )
        )
        rows = list(
            await s.scalars(
                select(FeatureUsage).where(FeatureUsage.user_id == uid, FeatureUsage.part == "mood")
            )
        )
    assert profile is not None and profile.collage_key in mood_keys
    assert all(b.gen_paid == 3 and b.prompt_v == "v4" and b.plan for b in builds)
    assert builds[0].boards is not None and builds[0].boards[0] == {"n": 1, "status": "done"}
    by: dict[str, list[int]] = {}
    for r in rows:
        by.setdefault(r.feature, []).append(int(r.cost_usd_micro or 0))
    assert by["mood_plan"] == [11_000] * 3
    assert sorted(by["mood_gen"]) == [8_500] * 9 and sorted(by["mood_img"]) == [71_500] * 9
    assert len(by["mood_build"]) == 3
    assert int(await redis.get(mood_builds.usd_day_key())) == 3 * TRIPLE_USD
    # Шаг 8: итог сборки несёт время до замысла и до каждого мудборда и расход тройки.
    async with sm() as s:
        done = list(
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "mood_build_done")
            )
        )
    props = done[-1].props or {}
    assert {"plan_s", "b1_s", "b2_s", "b3_s", "total_s"} <= set(props)
    assert props["cents"] == TRIPLE_USD // 10_000

    # Повторная доставка той же задачи — ничего не делает.
    await mood_worker.run_mood_build(_ctx(sm, redis, mem_storage, rec), builds[-1].id)
    assert len(rec.plans) == 3 and len(rec.draws) == 9


async def test_worker_sends_her_photos_only_with_consent(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    no = await _user(sm, "+79000005011", face=False)
    await _profile(sm, no, photos=await _photos(mem_storage, no, ["face1", "body"]))
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, no, rec)
    assert got["collage"]["face"] is False
    assert rec.plans[0][0] == [] and "Своих фото я не даю" in rec.plans[0][1][0].text

    yes = await _user(sm, "+79000005012", face=True)
    await _profile(sm, yes, photos=await _photos(mem_storage, yes, ["body", "face2", "face1"]))
    rec2 = Recording()
    got = await _build(api, sm, redis, mem_storage, yes, rec2)
    assert got["collage"]["face"] is True and got["collage"]["photos"] == {
        "face1": "ok",
        "face2": "ok",
        "body": "ok",
    }
    photos, turns = rec2.plans[0]
    assert [p.slot for p in photos] == ["face1", "face2", "body"]
    assert "1 — лицо прямо; 2 — лицо в повороте; 3 — фигура в полный рост" in turns[0].text
    for p in photos:  # ужато до 1536 по длинной стороне, JPEG без EXIF
        with Image.open(io.BytesIO(p.data)) as im:
            assert im.format == "JPEG" and max(im.size) == mood_consts.PHOTO_MAX_PX
            assert not im.getexif()
    assert all(len(d[1]) == 3 for d in rec2.draws)
    async with sm() as s:
        b = await s.scalar(select(MoodBuild).where(MoodBuild.user_id == yes))
    assert b is not None
    # Каждый вызов с её фото — в журнале сборки (M-4): замысел и три картинки.
    assert sorted(b.face_request_ids)[-1] == "resp-plan" and len(b.face_request_ids) == 4
    # Её фото не копируются в хранилище и в чужое не кладутся.
    assert not [k for k in mem_storage.store if k.startswith("mood-face/")]


async def test_worker_draws_without_the_photo_the_model_rejected(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005013", face=True)
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["face1", "face2", "body"]))
    rec = Recording(verdicts={"face2": "minor"})
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    c = got["collage"]
    assert (c["status"], c["face_skip"], c["photos"]["face2"]) == ("done", "photo_bad", "minor")
    assert all([p.slot for p in d[1]] == ["face1", "body"] for d in rec.draws)


async def test_one_missing_board_is_redrawn_for_free(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005014")
    await _profile(sm, uid)
    err = ImageError("no_image", charged=True, spend=DRAW_SPEND)
    rec = Recording(draw_errors={2: [err]})
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    c = got["collage"]
    assert c["status"] == "done" and [b["status"] for b in c["boards"]] == ["done"] * 3
    assert sorted(n for n, _p, _t in rec.draws) == [1, 2, 2, 3]
    assert got["gen_left"] == 1
    async with sm() as s:
        b = await s.scalar(select(MoodBuild).where(MoodBuild.user_id == uid))
        gens = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_gen"
            )
        )
    assert b is not None and b.gen_paid == 4 and gens == 4  # брак оплачен — «Деньги» видят


async def test_two_of_three_is_done_and_counted(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005015")
    await _profile(sm, uid)
    rec = Recording(draw_errors={3: [ImageError("http_500"), ImageError("http_500")]})
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    c = got["collage"]
    assert c["status"] == "done" and [b["status"] for b in c["boards"]] == [
        "done",
        "done",
        "failed",
    ]
    assert c["boards"][2]["image_url"] is None and got["gen_left"] == 1
    assert len([k for k in mem_storage.store if k.startswith("mood/")]) == 2


async def test_one_of_three_fails_and_spends_nothing(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005016")
    await _profile(sm, uid)
    rec = Recording(draw_errors={2: [ImageError("refused")], 3: [ImageError("refused")]})
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert (got["collage"]["status"], got["collage"]["error"], got["gen_left"]) == (
        "failed",
        "refused",
        2,
    )
    # Готовый первый мудборд неудачной сборки не остаётся в хранилище.
    assert not [k for k in mem_storage.store if k.startswith("mood/")]
    assert [(b["status"], b["image_url"]) for b in got["collage"]["boards"]] == [
        ("failed", None)
    ] * 3


async def test_plan_failure_is_charged_but_not_counted(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    ops_sent: list[dict[str, Any]],
) -> None:
    uid = await _user(sm, "+79000005017")
    await _profile(sm, uid)
    err = ImageError("plan_bad", charged=True, spend=PLAN_SPEND)
    rec = Recording(plan_error=err)
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert (got["collage"]["status"], got["collage"]["error"], got["gen_left"]) == (
        "failed",
        "plan_bad",
        2,
    )
    assert rec.draws == [] and int(await redis.get(mood_builds.usd_day_key())) == 11_000

    # Ключ отозван — сигнал владельцу.
    errs = {n: [ImageError("auth")] * 2 for n in (1, 2, 3)}
    got = await _build(api, sm, redis, mem_storage, uid, Recording(draw_errors=errs))
    assert got["collage"]["error"] == "auth"
    assert [k["payload"]["reason"] for k in ops_sent] == ["auth"]


async def test_worker_fails_without_v4_answers_or_consent(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    old = await _user(sm, "+79000005018")
    await _profile(sm, old, v4=False)
    got = await _build(api, sm, redis, mem_storage, old)
    assert (got["collage"]["error"], got["gen_left"]) == ("no_answers", 2)

    no = await _user(sm, "+79000005019", consent=False)
    await _profile(sm, no)
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, no, rec)
    assert got["collage"]["error"] == "consent" and rec.plans == []


async def test_try_continues_the_same_conversation(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005024")
    await _profile(sm, uid)
    r = await _start(api, uid, trigger="try")
    assert (r.status_code, r.json()["error"]) == (409, "style_nothing_to_build")
    rec = Recording()
    await _build(api, sm, redis, mem_storage, uid, rec)
    got = await _build(api, sm, redis, mem_storage, uid, rec, trigger="try")
    assert got["collage"]["status"] == "done"
    _, turns = rec.plans[1]
    assert [t.role for t in turns] == ["user", "assistant", "user"]
    assert turns[1].text.startswith("1. Утро у моря")
    assert "три неожиданных стилевых направления" in turns[2].text
    assert [t.role for t in rec.draws[-1][2]] == ["user", "assistant", "user", "assistant", "user"]


async def test_revoke_mid_build_cuts_photos_from_drawing(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005025", face=True)
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["face1"]))

    async def _revoke() -> None:
        async with sm() as s, s.begin():
            await s.execute(update(User).where(User.id == uid).values(mood_face_consent=False))

    rec = Recording(on_plan=_revoke)
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert got["collage"]["status"] == "done"
    assert len(rec.plans[0][0]) == 1 and all(d[1] == [] for d in rec.draws)
    # Вызов с её фото успел уйти — просьба об удалении сразу (M-4).
    assert await redis.smembers(mood_builds.DELETE_REQUESTS_KEY) == {"resp-plan"}
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)


async def test_parallel_starts_make_one_build(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    """Последняя сборка окна с двух устройств разом: одна встаёт, вторая — 409 (5.3)."""
    uid = await _user(sm, "+79000005020")
    await _profile(sm, uid)
    rs = await asyncio.gather(*(_start(api, uid) for _ in range(4)))
    codes = sorted(r.status_code for r in rs)
    assert codes == [202, 409, 409, 409], [r.text for r in rs]
    async with sm() as s:
        n = await s.scalar(select(func.count()).where(MoodBuild.user_id == uid))
    assert n == 1 and len(queued) == 1


async def test_no_push_while_she_watches_and_no_person_data_outside(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pushes: list[str] = []

    async def _notify(_sm: Any, **kw: Any) -> push_service.NotifyResult:
        pushes.append(kw["event_type"])
        return push_service.NotifyResult(sent=1)

    monkeypatch.setattr(mood_worker.push_service, "notify", _notify)
    phone = "+79000005021"
    uid = await _user(sm, phone)
    await _profile(sm, uid)

    await presence.mark_mood_view(redis, uid)
    rec = Recording()
    await _build(api, sm, redis, mem_storage, uid, rec)
    assert pushes == []  # она на экране ожидания — хватает сокета

    await presence.clear_mood_view(redis, uid)
    await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    assert pushes == ["mood:ready"]

    # Наружу — ни номера, ни города: только ответы теста.
    for turns in [t for _p, t in rec.plans] + [t for _n, _p, t in rec.draws]:
        outside = " ".join(t.text for t in turns)
        assert phone not in outside and phone[1:] not in outside and "Казань" not in outside


async def test_failed_rebuild_keeps_last_triple(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    """Неудачная пересборка не прячет готовую тройку: результат показывает то, что у неё есть."""
    uid = await _user(sm, "+79000005022")
    await _profile(sm, uid)
    first = await _build(api, sm, redis, mem_storage, uid)
    r = await _start(api, uid, trigger="rebuild")
    bad = r.json()["build_id"]
    await mood_worker.run_mood_build(
        _ctx(sm, redis, mem_storage, Recording(plan_error=ImageError("http_500"))), bad
    )
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["collage"]["build_id"] == first["collage"]["build_id"]
    assert state["collage"]["status"] == "done" and state["gen_left"] == 1
    assert state["last_failed"] == {"build_id": bad, "error": "http_500"}


async def test_sweeps_stale_builds_and_face_orphans(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005023")
    await _profile(sm, uid)
    r = await _start(api, uid)
    build_id = r.json()["build_id"]
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodBuild)
            .where(MoodBuild.id == build_id)
            .values(created_at=datetime.now(UTC) - timedelta(minutes=10))
        )
    assert await mood_worker.sweep_mood_stale({"sm": sm}) == 1
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert (state["collage"]["status"], state["collage"]["error"], state["gen_left"]) == (
        "failed",
        "timeout",
        2,
    )

    await mem_storage.put("mood-face/orphan.jpg", b"x", "image/jpeg")
    await redis.zadd(mood_worker.FACE_PENDING, {"mood-face/orphan.jpg": 1.0})
    ctx = {"app_redis": redis, "storage": mem_storage}
    assert await mood_worker.sweep_mood_face_orphans(ctx) == 1
    assert "mood-face/orphan.jpg" not in mem_storage.store


# ── «Вернуть прежний», «Сбросить», удаление аккаунта, согласие ────────────────────────────────


async def test_restore_prev_is_free(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005030")
    await _profile(sm, uid)
    r = await api.post(
        "/style/collage/restore",
        json={"req_id": "restore-0001", "trigger": "refine"},
        headers=_auth(uid),
    )
    assert r.status_code == 404
    first = await _build(api, sm, redis, mem_storage, uid)
    second = await _build(api, sm, redis, mem_storage, uid, trigger="meh", reason="mood")
    assert second["gen_left"] == 0
    r = await api.post(
        "/style/collage/restore",
        json={"req_id": "restore-0002", "trigger": "refine"},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    back = r.json()
    assert back["image_url"] == first["collage"]["image_url"] and back["gen_left"] == 0
    assert [b["image_url"] for b in back["boards"]] == [
        b["image_url"] for b in first["collage"]["boards"]
    ]
    again = await api.post(
        "/style/collage/restore",
        json={"req_id": "restore-0002", "trigger": "refine"},
        headers=_auth(uid),
    )
    assert again.json()["build_id"] == back["build_id"]
    async with sm() as s:
        profile = await s.get(StyleProfile, uid)
    assert profile is not None and f"memory://{profile.collage_key}" == back["image_url"]
    # Обе тройки на месте: прежняя восстановлена, текущая — «прежняя» для неё.
    assert len([k for k in mem_storage.store if k.startswith("mood/")]) == 6


async def test_reset_and_account_deletion_leave_no_moodboards_or_photos(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79000005031", face=True)
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["face1"]))
    rec = Recording()
    await _build(api, sm, redis, mem_storage, uid, rec)
    await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")

    r = await api.delete("/style/profile", headers=_auth(uid))
    assert r.status_code == 204
    assert not [k for k in mem_storage.store if k.startswith(("mood/", "mood4/"))]
    # Замысел (один id у заглушки) и шесть картинок двух сборок.
    assert len(await redis.smembers(mood_builds.DELETE_REQUESTS_KEY)) == 7
    async with sm() as s:
        left = await s.scalar(select(func.count()).where(MoodBuild.user_id == uid))
    assert left == 0
    # «Сбросить → Собрать» лимит не обходит: две сборки уже потрачены.
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["body"]))
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["collage"] is None and state["gen_left"] == 0

    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)
    # Дальше проверяем удаление аккаунта, а не лимит: нужна ещё одна сборка.
    monkeypatch.setattr(mood_consts, "BUILDS_PER_USER_DAY", 9)
    monkeypatch.setitem(
        entitlements.LIMITS,
        "free",
        dataclasses.replace(entitlements.LIMITS["free"], mood_builds_per_window=3),
    )
    await _build(api, sm, redis, mem_storage, uid, Recording())
    assert [k for k in mem_storage.store if k.startswith("mood/")]
    import app.core.redis as core_redis

    monkeypatch.setattr(core_redis, "redis", redis)
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    assert not [k for k in mem_storage.store if k.startswith(("mood/", "mood4/"))]
    assert len(await redis.smembers(mood_builds.DELETE_REQUESTS_KEY)) == 4
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)
    async with sm() as s:
        left = await s.scalar(select(func.count()).where(MoodBuild.user_id == uid))
    assert left == 0


async def test_face_consent_grant_and_revoke(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005032", photo="tryon/her3.jpg")
    await _profile(sm, uid, photos=await _photos(mem_storage, uid, ["face1"]))

    r = await api.post(
        "/users/me/mood-face-consent",
        json={"granted": True, "only_me": True, "platform": "ios"},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    assert r.json()["mood_face_consent"] is True
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["face_consent"] is True and state["has_body_photo"] is True

    got = await _build(api, sm, redis, mem_storage, uid, Recording())
    assert got["collage"]["face"] is True

    r = await api.post("/users/me/mood-face-consent", json={"granted": False}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["mood_face_consent"] is False
    assert len(await redis.smembers(mood_builds.DELETE_REQUESTS_KEY)) == 4
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)
    async with sm() as s:
        rows = list(
            await s.scalars(
                select(UserConsent).where(UserConsent.user_id == uid).order_by(UserConsent.id)
            )
        )
    assert [(c.mood_face, c.mood_face_v) for c in rows[-2:]] == [
        (True, mood_consts.FACE_CONSENT_V_STYLE),
        (False, mood_consts.FACE_CONSENT_V_STYLE),
    ]
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    assert got["collage"]["face"] is False and rec.plans[0][0] == []


# ── шеринг, жалобы, CRM ───────────────────────────────────────────────────────────────────────


async def test_share_mood_renders_story_and_caches(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005040")
    await _profile(sm, uid)
    r = await api.post("/style/share", json={"kind": "mood"}, headers=_auth(uid))
    assert (r.status_code, r.json()["error"]) == (409, "mood_nothing_to_share")

    await _build(api, sm, redis, mem_storage, uid)
    r = await api.post("/style/share", json={"kind": "mood"}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["expires_in"] == mood_share.SHARE_URL_TTL_SEC and got["face"] is False
    key = got["url"].removeprefix("memory://")
    assert key.startswith("mood-share/")
    with Image.open(io.BytesIO(mem_storage.store[key])) as im:
        assert im.size == (mood_share.W, mood_share.H) and im.format == "JPEG"
    again = (await api.post("/style/share", json={"kind": "mood"}, headers=_auth(uid))).json()
    assert again["url"] == got["url"]


def test_share_renderers_hold_layout() -> None:
    collage = _png((800, 1200))
    mood = mood_share.render_mood(collage, ["нежно", "смело", "легко"], ["#E8C4C4", "#2B2A33"])
    stars = mood_share.render_stars(
        glyph="♏",
        name="Скорпион",
        venus="Венера в Весах",
        taste="Любишь глубокие цвета и чистые линии без лишнего блеска",
        palette=["#2B2A33", "#8E3B46"],
    )
    for blob in (mood, stars):
        with Image.open(io.BytesIO(blob)) as im:
            assert im.size == (1080, 1920)
            assert not im.getexif()


async def test_report_collage_and_crm_queue(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    ops_sent: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79000005041")
    other = await _user(sm, "+79000005042")
    mod = await _user(sm, "+79000005043", moderator=True)
    await _profile(sm, uid)
    got = await _build(api, sm, redis, mem_storage, uid)
    build_id = got["collage"]["build_id"]

    body = {"build_id": build_id, "reason": "someone_else", "comment": "  это не я  "}
    assert (
        await api.post("/style/collage/report", json=body, headers=_auth(other))
    ).status_code == 404
    assert (
        await api.post("/style/collage/report", json=body, headers=_auth(uid))
    ).status_code == 204
    assert (
        await api.post("/style/collage/report", json=body, headers=_auth(uid))
    ).status_code == 204
    assert [k["payload"]["reason"] for k in ops_sent] == ["someone_else"]

    assert (await api.get("/admin/mood-reports", headers=_auth(uid))).status_code == 403
    page = (await api.get("/admin/mood-reports", headers=_auth(mod))).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert (item["reason"], item["comment"], item["face_used"]) == (
        "someone_else",
        "это не я",
        False,
    )
    assert item["image_url"].startswith("memory://mood/")
    r = await api.post(
        f"/admin/mood-reports/{item['id']}/resolve",
        json={"status": "actioned", "note": "поправили промпт"},
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["status"] == "actioned"
    async with sm() as s:
        actions = list(await s.scalars(select(AdminAuditLog.action).order_by(AdminAuditLog.id)))
        report = await s.scalar(select(MoodReport))
    assert actions == [AdminAuditAction.MOOD_REPORT_VIEW, AdminAuditAction.MOOD_REPORT_RESOLVED]

    # Удаление аккаунта: жалоба остаётся без владельца, снимок — для разбора.
    assert report is not None and report.user_id == uid
    import app.core.redis as core_redis

    monkeypatch.setattr(core_redis, "redis", redis)
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    async with sm() as s:
        report = await s.scalar(select(MoodReport))
    assert report is not None and report.user_id is None


# ── тексты, события, «Деньги» ─────────────────────────────────────────────────────────────────


def test_push_copy_events_and_money_know_mood() -> None:
    ready = push_copy.copy_for("mood:ready")
    failed = push_copy.copy_for("mood:failed")
    assert ready.title == "Мудборды готовы" and failed.title == "Мудборды не нарисовались"
    for t in (ready.title, ready.body, failed.title, failed.body):
        assert "—" not in t

    ok = analytics.check_client_props("client:mood_rebuild", {"trigger": "meh", "reason": "not_me"})
    assert ok[2] is None
    bad = analytics.check_client_props("client:mood_consent", {"choice": "maybe"})
    assert bad[2] == "schema_bad_value"
    assert "mood_build_done" in analytics.SERVER_ACTOR_EVENTS
    assert "mood" in money_monthly.FEATURE_KEYS
    assert {"mood_plan", "mood_gen", "mood_img"} <= set(money_monthly._MOOD_COST)


async def test_paid_plans_count_triples(sm: SM) -> None:
    """Шаг 5.3 (владелец 18.11): Basic — 2 тройки за 30 дней доступа (окно — весь срок), Pro — 2 в
    неделю внутри срока, последняя неделя обрезана концом периода."""
    from app.models.new_accent import AccessPeriod

    now = datetime.now(UTC)
    for phone, plan in (("+79000005101", "basic"), ("+79000005102", "pro")):
        uid = await _user(sm, phone)
        async with sm() as s, s.begin():
            p = AccessPeriod(
                user_id=uid,
                plan=plan,
                starts_at=now - timedelta(days=10),
                ends_at=now + timedelta(days=20),
                source="payment",
            )
            s.add(p)
            await s.flush()
            pid = p.id
        async with sm() as s:
            user = await s.get(User, uid)
            assert user is not None
            w = await mood_builds.window(s, user, now)
        assert w.limit == 2
        if plan == "basic":
            assert w.key == f"p{pid}" and w.end is not None
            assert abs((w.end - (now + timedelta(days=20))).total_seconds()) < 5
        else:
            assert w.key == f"p{pid}-w7-1" and w.end is not None
            assert abs((w.end - (now + timedelta(days=4))).total_seconds()) < 5
