"""Волна 5: коллаж мудборда (`docs/research/new-accent-2026-10-13/21-wave5-spec.md`).

Провайдер Higgsfield на подменённом транспорте (вход по модели, опрос, отмена, «деньги могли
уйти»), лимит генераций по окнам, сборка воркером на заглушке (её фото, брак, сбой без счёта),
согласие на её фото, «Вернуть прежний», «Сбросить» и удаление аккаунта без хвостов в хранилище,
картинка шеринга, жалобы и CRM. Сеть закрыта conftest'ом — живых вызовов здесь нет.
"""

from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_analytics_v2 import _prod_settings

from app.api import style as style_api
from app.api.deps import get_mood_build_enqueuer
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.admin_audit_log import AdminAuditLog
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
from app.services.mood import prompt as mood_prompt
from app.services.mood import share as mood_share
from app.services.mood.provider import (
    MODEL_INPUTS,
    DrawRequest,
    DrawResult,
    HiggsfieldProvider,
    ImageError,
    RefImage,
    StubProvider,
    make_provider,
    normalize_image,
)
from app.services.storage import MemoryStorageProvider
from app.workers import mood as mood_worker

SM = async_sessionmaker[AsyncSession]
BASE = "https://hf.test"
QWEN = "alibaba/qwen-image-3/edit"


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


@pytest.fixture(autouse=True)
def _collage_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Проверка коллажа по умолчанию ответила «чисто»: без ответа коллаж с её лицом не показывается
    (владелец 23.10), а в тестах Anthropic нет. Тесты брака и сбоя проверки подменяют её сами."""

    async def _clean(_s: Any, _img: bytes, **_k: Any) -> tuple[mood_prompt.Verdict, None]:
        return mood_prompt.Verdict("none", False, False, False, False), None

    monkeypatch.setattr(mood_prompt, "check", _clean)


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


async def _profile(sm: SM, uid: int, *, status: dict[str, str] | None = None) -> None:
    async with sm() as s, s.begin():
        s.add(
            StyleProfile(
                user_id=uid,
                answers={
                    "status": status or {"1": "me", "2": "want", "3": "pretty"},
                    "avoid": ["none"],
                    "refine": {"plant": None, "place": [], "phrase": None},
                },
                words=["нежно", "смело", "легко"],
                palette=[{"hex": "#E8C4C4", "name": "пудра"}, {"hex": "#2B2A33", "name": "графит"}],
                animal="lisa",
                completed_at=datetime.now(UTC),
                answers_rev=1,
            )
        )


def _ctx(sm: SM, redis: Redis, storage: MemoryStorageProvider, provider: Any) -> dict[str, Any]:
    return {"sm": sm, "app_redis": redis, "storage": storage, "mood_provider": provider}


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
    await mood_worker.run_mood_build(_ctx(sm, redis, storage, provider or StubProvider()), build_id)
    got = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert got["collage"]["build_id"] == build_id
    return dict(got)


class Recording:
    """Обёртка над заглушкой: запоминает запросы, может бросать ошибки по очереди."""

    def __init__(self, errors: list[ImageError] | None = None) -> None:
        self.inner = StubProvider()
        self.calls: list[DrawRequest] = []
        self.errors = list(errors or [])
        self.name = "higgsfield"
        self.model = QWEN

    async def estimate(self, req: DrawRequest) -> int:
        return 40_000

    async def draw(self, req: DrawRequest) -> DrawResult:
        self.calls.append(req)
        if self.errors:
            raise self.errors.pop(0)
        res = await self.inner.draw(req)
        return DrawResult(
            res.image, self.name, self.model, req.seed, 40_000, f"req-{len(self.calls)}"
        )


# ── провайдер Higgsfield ──────────────────────────────────────────────────────────────────────


class FakeKV:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = value

    async def delete(self, *keys: str) -> int:
        return sum(1 for k in keys if self.data.pop(k, None) is not None)


class HF:
    """Сценарий Higgsfield на `httpx.MockTransport`: статусы опроса по очереди."""

    def __init__(self, statuses: list[str], *, submit: list[int] | None = None) -> None:
        self.statuses = list(statuses)
        self.submit_codes = list(submit or [200])
        self.log: list[httpx.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.uploads = 0
        self.cancelled = False

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.log.append(req)
        url = str(req.url)
        if url == f"{BASE}/files/generate-upload-url":
            self.uploads += 1
            return httpx.Response(
                200,
                json={
                    "upload_url": "https://upload.test/put",
                    "upload_headers": {"Content-Type": "image/webp"},
                    "public_url": f"https://cdn.test/ref-{self.uploads}.webp",
                },
            )
        if url == "https://upload.test/put":
            return httpx.Response(200)
        if url == f"{BASE}/estimate/{QWEN}":
            return httpx.Response(200, json={"usd": 0.05})
        if url == f"{BASE}/{QWEN}":
            self.bodies.append(json.loads(req.content))
            code = self.submit_codes.pop(0) if self.submit_codes else 200
            if code == 4031:
                return httpx.Response(403, json={"detail": "not_enough_credits"})
            if code != 200:
                return httpx.Response(code, json={"detail": "x"})
            return httpx.Response(
                200,
                json={
                    "request_id": "r1",
                    "status": "queued",
                    "cancel_url": f"{BASE}/requests/r1/cancel",
                },
            )
        if url == f"{BASE}/requests/r1/status":
            st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            body: dict[str, Any] = {"status": st}
            if st == "completed":
                body["images"] = [{"url": "https://cdn.test/out.png"}]
            return httpx.Response(200, json=body)
        if url == f"{BASE}/requests/r1/cancel":
            self.cancelled = True
            return httpx.Response(202)
        if url == "https://cdn.test/out.png":
            return httpx.Response(200, content=_png())
        return httpx.Response(404)


def _hf(scn: HF, *, kv: FakeKV | None = None, tick: float = 0.0) -> HiggsfieldProvider:
    s = get_settings().model_copy(update={"higgsfield_credentials": "kid:ksecret"})
    now = [0.0]

    def clock() -> float:
        now[0] += tick
        return now[0]

    async def no_sleep(_sec: float) -> None:
        return None

    def factory(_timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(scn.handler))

    return HiggsfieldProvider(
        s,
        kv,
        client_factory=factory,
        sleep=no_sleep,
        clock=clock,  # type: ignore[arg-type]
        model=QWEN,
        base_url=BASE,
        timeout_sec=60,
    )


def _req(**kw: Any) -> DrawRequest:
    refs = (
        RefImage("face", "image/jpeg", url="https://s3.test/mood-face/x.jpg?sig=1"),
        RefImage("board1", "image/webp", data=b"webp"),
    )
    return DrawRequest(
        prompt="a collage", negative="text", refs=refs, seed=7, idem_key="req:1:0", **kw
    )


async def test_hf_draw_happy_path_sends_strict_qwen_input() -> None:
    scn = HF(["in_progress", "completed"])
    kv = FakeKV()
    res = await _hf(scn, kv=kv).draw(_req())

    assert res.request_id == "r1" and res.cost_usd_micro == 50_000 and res.provider == "higgsfield"
    assert Image.open(io.BytesIO(res.image)).size == (64, 96)
    body = scn.bodies[0]
    # Её фото — нашей ссылкой, в их хранилище не загружается; наша доска — один раз.
    assert body["image_urls"] == [
        "https://s3.test/mood-face/x.jpg?sig=1",
        "https://cdn.test/ref-1.webp",
    ]
    assert scn.uploads == 1
    assert body["prompt_extend"] is False and body["enable_thinking"] is False
    assert (body["aspect_ratio"], body["resolution"], body["seed"]) == ("2:3", "2k", 7)
    assert set(body) <= {
        "prompt",
        "image_urls",
        "negative_prompt",
        "seed",
        "aspect_ratio",
        "resolution",
        "prompt_extend",
        "enable_thinking",
    }
    submit = next(r for r in scn.log if str(r.url) == f"{BASE}/{QWEN}")
    assert submit.headers["Authorization"] == "Key kid:ksecret"
    assert submit.headers["Idempotency-Key"] == "req:1:0"
    assert kv.data == {"mood:refs:board1": "https://cdn.test/ref-1.webp"}

    # Второй раз доска берётся из кэша — заливки нет.
    scn2 = HF(["completed"])
    await _hf(scn2, kv=kv).draw(_req())
    assert scn2.uploads == 0


@pytest.mark.parametrize("final", ["failed", "nsfw", "canceled"])
async def test_hf_failed_states_are_not_charged(final: str) -> None:
    with pytest.raises(ImageError) as exc:
        await _hf(HF([final])).draw(_req())
    assert (exc.value.reason, exc.value.charged, exc.value.request_id) == (final, False, "r1")


async def test_hf_timeout_in_queue_cancels_without_charge() -> None:
    scn = HF(["queued"])
    with pytest.raises(ImageError) as exc:
        await _hf(scn, tick=7.0).draw(_req())
    assert exc.value.reason == "timeout" and exc.value.charged is False
    assert scn.cancelled


async def test_hf_timeout_in_progress_counts_as_charged() -> None:
    scn = HF(["in_progress"])
    with pytest.raises(ImageError) as exc:
        await _hf(scn, tick=7.0).draw(_req())
    assert exc.value.reason == "timeout" and exc.value.charged is True
    assert exc.value.cost_usd_micro == 50_000
    assert not scn.cancelled


# 400 — не ошибка, а ожидание места (3.2): `test_mood_dod.test_hf_waits_on_400_*`.
@pytest.mark.parametrize(("code", "reason"), [(401, "auth"), (4031, "credits"), (422, "bad_input")])
async def test_hf_submit_errors(code: int, reason: str) -> None:
    with pytest.raises(ImageError) as exc:
        await _hf(HF(["completed"], submit=[code])).draw(_req())
    assert exc.value.reason == reason and exc.value.charged is False


async def test_hf_422_with_cached_refs_reuploads_once() -> None:
    """Сверка 26.10: протухшая у Higgsfield ссылка на доску из кэша давала 422 до конца 12 часов
    кэша. Теперь кэш сбрасывается, доска заливается заново, запуск повторяется один раз."""
    kv = FakeKV()
    kv.data["mood:refs:board1"] = "https://cdn.test/stale.webp"
    scn = HF(["completed"], submit=[422, 200])
    res = await _hf(scn, kv=kv).draw(_req())
    assert res.request_id == "r1" and scn.uploads == 1
    assert scn.bodies[0]["image_urls"][1] == "https://cdn.test/stale.webp"
    assert scn.bodies[1]["image_urls"][1] == "https://cdn.test/ref-1.webp"
    keys = [r.headers["Idempotency-Key"] for r in scn.log if str(r.url) == f"{BASE}/{QWEN}"]
    assert keys == ["req:1:0", "req:1:0:refs"]


async def test_hf_422_without_cached_refs_is_not_retried() -> None:
    scn = HF(["completed"], submit=[422, 200])
    with pytest.raises(ImageError) as exc:
        await _hf(scn, kv=FakeKV()).draw(_req())
    assert exc.value.reason == "bad_input" and len(scn.bodies) == 1


async def test_hf_submit_retries_5xx_with_same_idempotency_key() -> None:
    scn = HF(["completed"], submit=[503, 200])
    res = await _hf(scn).draw(_req())
    assert res.request_id == "r1"
    keys = [r.headers["Idempotency-Key"] for r in scn.log if str(r.url) == f"{BASE}/{QWEN}"]
    assert keys == ["req:1:0", "req:1:0"]


async def test_hf_cancel_ignores_foreign_host() -> None:
    p = _hf(HF(["queued"]))
    sent: list[str] = []

    class C:
        async def post(self, url: str, **_kw: Any) -> None:
            sent.append(url)

    await p._cancel(C(), "r1", "https://evil.test/requests/r1/cancel")  # type: ignore[arg-type]
    # Гейт 26.10: хост, который лишь начинается с базы, — чужой (ключ ушёл бы туда).
    await p._cancel(C(), "r1", "https://hf.test.evil.com/requests/r1/cancel")  # type: ignore[arg-type]
    await p._cancel(C(), "r1", None)  # type: ignore[arg-type]
    assert sent == []


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.test/out.png",
        "https://169.254.169.254/latest/meta-data",
        "https://127.0.0.1/out.png",
        "https://[::1]/out.png",
        "https://10.0.0.5/out.png",
        "https://localhost/out.png",
        "https://user:pw@cdn.test/out.png",
        "https://cdn.test:8443/out.png",
        "https://2130706433/out.png",
        "https://127.1/out.png",
        "https://0x7f000001/out.png",
        "https://localhost./out.png",
        "https://100.64.1.1/out.png",
    ],
)
async def test_hf_download_refuses_internal_and_odd_urls(url: str) -> None:
    """Гейт 26.10, M-1 новой поверхности: адрес картинки из ответа — не повод ходить внутрь."""
    p = _hf(HF(["completed"]))
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(str(req.url))
        return httpx.Response(200, content=_png())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ImageError) as exc:
            await p._download(client, url, "r1", 5)
    assert exc.value.reason == "download" and exc.value.charged is True
    assert hits == []


async def test_hf_download_caps_size_and_ignores_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.mood import provider as mood_provider

    p = _hf(HF(["completed"]))
    monkeypatch.setattr(mood_provider, "MAX_IMAGE_BYTES", 100)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/big.png":
            return httpx.Response(200, content=b"x" * 101)
        if req.url.path == "/hop.png":
            return httpx.Response(302, headers={"Location": "https://127.0.0.1/secret"})
        return httpx.Response(500)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        for path in ("/big.png", "/hop.png"):
            with pytest.raises(ImageError):
                await p._download(client, f"https://cdn.test{path}", "r1", 5)


async def test_hf_upload_refuses_internal_upload_url() -> None:
    """Подменённый `upload_url` не получает её доску: заливки нет, генерация падает."""
    scn = HF(["completed"])
    base_handler = scn.handler

    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == f"{BASE}/files/generate-upload-url":
            scn.log.append(req)
            return httpx.Response(
                200,
                json={"upload_url": "https://192.168.1.10/put", "public_url": "https://cdn.test/r"},
            )
        return base_handler(req)

    scn.handler = handler  # type: ignore[method-assign]
    with pytest.raises(ImageError) as exc:
        await _hf(scn).draw(_req())
    assert exc.value.reason == "upload_bad_url"
    assert not any(r.method == "PUT" for r in scn.log)


def test_model_inputs_follow_each_schema() -> None:
    req = _req()
    urls = [f"https://cdn.test/{i}.webp" for i in range(20)]
    qwen = MODEL_INPUTS[QWEN](req, urls)
    grok = MODEL_INPUTS["xai/grok-imagine-image-2.0"](req, urls)
    flare = MODEL_INPUTS["marketing-studio/image/flare"](req, urls)
    assert (len(qwen["image_urls"]), len(grok["image_urls"]), len(flare["image_urls"])) == (
        3,
        10,
        16,
    )
    assert "negative_prompt" not in grok and "negative_prompt" not in flare
    assert flare["enhance_prompt"] is False
    assert "Avoid: text" in grok["prompt"]


def test_make_provider_and_normalize() -> None:
    s = get_settings()
    off = s.model_copy(update={"mood_image_provider": "off"})
    no_key = s.model_copy(
        update={"mood_image_provider": "higgsfield", "higgsfield_credentials": ""}
    )
    hf = s.model_copy(update={"mood_image_provider": "higgsfield", "higgsfield_credentials": "a:b"})
    assert make_provider(off) is None and make_provider(no_key) is None
    assert isinstance(make_provider(hf), HiggsfieldProvider)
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
        mood_collage_enabled=True, mood_image_provider="higgsfield", higgsfield_credentials="a:b"
    )
    assert ok.mood_problems == ()
    no_key = _prod_settings(mood_collage_enabled=True, mood_image_provider="higgsfield")
    assert any("HIGGSFIELD_CREDENTIALS" in p for p in no_key.mood_problems)
    stub = _prod_settings(mood_collage_enabled=True, mood_image_provider="stub")
    assert any("stub" in p for p in stub.mood_problems)
    off_flag = _prod_settings(mood_collage_enabled=False, mood_image_provider="off")
    assert off_flag.mood_problems == ()
    assert isinstance(ok, Settings)


def test_literal_env_typo_does_not_crash_start() -> None:
    """Гейт 26.10, прод M-2: регистр прощается, опечатка — запасное значение и причина в гарде."""
    case = _prod_settings(
        mood_collage_enabled=True,
        mood_image_provider=" Higgsfield ",
        higgsfield_credentials="a:b",
        stylist_provider="ANTHROPIC",
        shop_profile_v2="Shadow",
    )
    assert (case.mood_image_provider, case.stylist_provider, case.shop_profile_v2) == (
        "higgsfield",
        "anthropic",
        "shadow",
    )
    typo = _prod_settings(
        mood_collage_enabled=True,
        mood_image_provider="higsfield",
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
    assert first["status"] == "queued" and first["ai"] is True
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
) -> None:
    uid = await _user(sm, "+79000005005")
    await _profile(sm, uid)
    # Сбой у провайдера лимит не тратит (5.4).
    failed = await _build(api, sm, redis, mem_storage, uid, Recording([ImageError("failed")]))
    assert failed["collage"]["status"] == "failed" and failed["gen_left"] == 2

    for trigger in ("first", "meh"):  # первый коллаж и одна перерисовка (D-189)
        extra = {"reason": "colors"} if trigger == "meh" else {}
        got = await _build(api, sm, redis, mem_storage, uid, trigger=trigger, **extra)
        assert got["collage"]["status"] == "done"
    assert got["gen_left"] == 0 and got["gen_next_at"] is not None

    r = await _start(api, uid, trigger="rebuild")
    assert r.status_code == 429
    body = r.json()
    assert body["error"] == "mood_gen_limit" and body["details"]["gen_next_at"]
    async with sm() as s:
        counted = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_build"
            )
        )
        keys = set(
            await s.scalars(
                select(FeatureUsage.period_key).where(
                    FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_build"
                )
            )
        )
    assert counted == 2 and keys == {"r90-0"}

    # Новое окно открывается через 90 дней от регистрации.
    async with sm() as s, s.begin():
        await s.execute(
            update(User)
            .where(User.id == uid)
            .values(created_at=datetime.now(UTC) - timedelta(days=91))
        )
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
    uid = await _user(sm, phone, face=True, photo="tryon/me.jpg")
    await _profile(sm, uid)
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert got["collage"]["face"] is False
    assert all(r.url is None for r in rec.calls[0].refs)
    r = await _start(api, uid, trigger="rebuild")
    assert r.status_code == 429

    consent = await api.post(
        "/users/me/mood-face-consent", json={"granted": True, "only_me": True}, headers=_auth(uid)
    )
    assert consent.status_code == 403


# ── воркер ────────────────────────────────────────────────────────────────────────────────────


async def test_worker_builds_collage_and_keeps_two(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Референсы владельца в репозитории занимают места первыми — здесь проверяем выбор досок.
    monkeypatch.setattr(mood_worker, "_owner_refs", lambda: [])
    # Тут важна чистка старых файлов, а не лимит тарифа: нужны три сборки подряд.
    monkeypatch.setitem(
        entitlements.LIMITS,
        "free",
        dataclasses.replace(entitlements.LIMITS["free"], mood_builds_per_window=3),
    )
    uid = await _user(sm, "+79000005010")
    await _profile(sm, uid)
    rec = Recording()
    first = await _build(api, sm, redis, mem_storage, uid, rec)
    c = first["collage"]
    assert (c["status"], c["face"], c["face_skip"], c["has_prev"]) == ("done", False, None, False)
    assert c["image_url"].startswith("memory://mood/") and c["width"] and c["height"]
    # Доски «Это я» и «Хочу так» уходят референсами, «Красиво» — нет.
    assert len(rec.calls[0].refs) == 2 and len(rec.calls[0].idem_key) == 32

    second = await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    third = await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    assert second["collage"]["has_prev"] and third["collage"]["has_prev"]
    mood_keys = sorted(k for k in mem_storage.store if k.startswith("mood/"))
    assert len(mood_keys) == 2  # текущий и прежний, позапрошлый удалён (4.2)

    async with sm() as s:
        profile = await s.get(StyleProfile, uid)
        builds = list(
            await s.scalars(
                select(MoodBuild).where(MoodBuild.user_id == uid).order_by(MoodBuild.id)
            )
        )
        gens = list(
            await s.scalars(
                select(FeatureUsage).where(
                    FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_gen"
                )
            )
        )
    assert profile is not None and profile.collage_key in mood_keys
    assert [b.provider_request_id for b in builds if b.status == "done"] == [
        "req-1",
        "req-2",
        "req-3",
    ]
    assert all(b.gen_paid == 1 and b.prompt_v == mood_prompt.PROMPT_V for b in builds)
    assert len(gens) == 3 and {g.cost_usd_micro for g in gens} == {40_000}
    assert int(await redis.get(mood_builds.usd_day_key())) == 120_000

    # Повторная доставка той же задачи — ничего не делает.
    await mood_worker.run_mood_build(_ctx(sm, redis, mem_storage, rec), builds[-1].id)
    assert len(rec.calls) == 3


async def test_worker_sends_her_photo_only_with_consent(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[str] = []

    async def _ok(_s: Any, _st: Any, _r: Any, key: str) -> str | None:
        checked.append(key)
        return None

    monkeypatch.setattr(mood_worker, "_face_check", _ok)
    await mem_storage.put("tryon/her.jpg", _png((800, 1200)), "image/png")

    no = await _user(sm, "+79000005011", face=False, photo="tryon/her.jpg")
    await _profile(sm, no)
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, no, rec)
    assert got["collage"]["face"] is False and got["collage"]["face_skip"] is None
    assert all(r.url is None for r in rec.calls[0].refs) and checked == []

    yes = await _user(sm, "+79000005012", face=True, photo="tryon/her.jpg")
    await _profile(sm, yes)
    rec2 = Recording()
    got = await _build(api, sm, redis, mem_storage, yes, rec2)
    assert got["collage"]["face"] is True
    face_ref = rec2.calls[0].refs[0]
    assert face_ref.url and face_ref.url.startswith("memory://mood-face/")
    # Копия её фото живёт только на время задачи.
    assert not [k for k in mem_storage.store if k.startswith("mood-face/")]
    assert await redis.zcard(mood_worker.FACE_PENDING) == 0
    assert checked == ["tryon/her.jpg"]
    async with sm() as s:
        b = await s.scalar(select(MoodBuild).where(MoodBuild.user_id == yes))
    # Флаг без строки журнала: версии текста нет — разбор коллажа с лицом не пишется.
    assert b is not None and b.consent_v is None and b.collage_read is None


async def test_worker_skips_photo_with_child(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _child(*_a: Any) -> str | None:
        return "child"

    monkeypatch.setattr(mood_worker, "_face_check", _child)
    await mem_storage.put("tryon/kid.jpg", _png(), "image/png")
    uid = await _user(sm, "+79000005013", face=True, photo="tryon/kid.jpg")
    await _profile(sm, uid)
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert (got["collage"]["face"], got["collage"]["face_skip"]) == (False, "child")
    assert all(r.url is None for r in rec.calls[0].refs)


async def test_worker_quality_retry_then_fail_does_not_count(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _bad(_s: Any, _img: bytes, **_k: Any) -> tuple[mood_prompt.Verdict, None]:
        return mood_prompt.Verdict("clear", False, False, False, False), None

    monkeypatch.setattr(mood_prompt, "check", _bad)
    uid = await _user(sm, "+79000005014")
    await _profile(sm, uid)
    rec = Recording()
    got = await _build(api, sm, redis, mem_storage, uid, rec)
    assert (got["collage"]["status"], got["collage"]["error"]) == ("failed", "quality")
    assert len(rec.calls) == 2 and "any lettering" in rec.calls[1].negative
    assert got["gen_left"] == 2
    async with sm() as s:
        gens = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == "mood_gen"
            )
        )
    assert gens == 2  # деньги ушли за обе попытки — «Деньги» видят, лимит — нет
    assert not [k for k in mem_storage.store if k.startswith("mood/")]


async def test_worker_charged_timeout_is_recorded_but_not_counted(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    ops_sent: list[dict[str, Any]],
) -> None:
    uid = await _user(sm, "+79000005015")
    await _profile(sm, uid)
    err = ImageError("timeout", charged=True, request_id="r9", cost_usd_micro=50_000)
    got = await _build(api, sm, redis, mem_storage, uid, Recording([err]))
    assert (got["collage"]["status"], got["collage"]["error"], got["gen_left"]) == (
        "failed",
        "timeout",
        2,
    )
    assert int(await redis.get(mood_builds.usd_day_key())) == 50_000

    # Ключ провайдера отозван — сигнал владельцу.
    got = await _build(api, sm, redis, mem_storage, uid, Recording([ImageError("auth")]))
    assert got["collage"]["error"] == "auth"
    assert [k["payload"]["reason"] for k in ops_sent] == ["auth"]


async def test_parallel_starts_make_one_build(
    api: httpx.AsyncClient, sm: SM, queued: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Последняя сборка окна с двух устройств разом: одна встаёт, вторая — 409 (5.3)."""
    uid = await _user(sm, "+79000005017")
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
    phone = "+79000005018"
    uid = await _user(sm, phone)
    await _profile(sm, uid)

    await presence.mark_mood_view(redis, uid)
    rec = Recording()
    await _build(api, sm, redis, mem_storage, uid, rec)
    assert pushes == []  # она на M10 — хватает сокета

    await presence.clear_mood_view(redis, uid)
    await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")
    assert pushes == ["mood:ready"]

    # Наружу — ни номера, ни города, ни её слов: только сцена и картинки.
    for req in rec.calls:
        outside = f"{req.prompt} {req.negative} {req.idem_key}"
        assert phone not in outside and phone[1:] not in outside
        assert "Казань" not in outside and "нежно" not in outside


async def test_failed_rebuild_keeps_last_collage(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    """Неудачная пересборка не прячет готовый коллаж: M11 показывает то, что у неё есть."""
    uid = await _user(sm, "+79000005019")
    await _profile(sm, uid)
    first = await _build(api, sm, redis, mem_storage, uid)
    r = await _start(api, uid, trigger="rebuild")
    bad = r.json()["build_id"]
    await mood_worker.run_mood_build(
        _ctx(sm, redis, mem_storage, Recording([ImageError("failed")])), bad
    )
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["collage"]["build_id"] == first["collage"]["build_id"]
    assert state["collage"]["status"] == "done" and state["gen_left"] == 1


async def test_board_refs_fall_back_when_nothing_is_me() -> None:
    answers = {"status": {"1": "pretty", "2": "pretty"}}
    assert mood_worker._board_refs(answers, 3) == []
    assert len(mood_worker._board_refs(answers, 3, need_one=True)) == 2
    mixed = {"status": {"1": "pretty", "2": "want", "3": "me"}}
    picked = mood_worker._board_refs(mixed, 3, need_one=True)
    assert len(picked) == 2  # «Красиво» не нужна, когда есть «Это я» и «Хочу так»


async def test_sweeps_stale_builds_and_face_orphans(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005016")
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
    uid = await _user(sm, "+79000005020")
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
    again = await api.post(
        "/style/collage/restore",
        json={"req_id": "restore-0002", "trigger": "refine"},
        headers=_auth(uid),
    )
    assert again.json()["build_id"] == back["build_id"]
    async with sm() as s:
        profile = await s.get(StyleProfile, uid)
    assert profile is not None and f"memory://{profile.collage_key}" == back["image_url"]


async def test_reset_and_account_deletion_leave_no_collages(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok(*_a: Any) -> str | None:
        return None

    monkeypatch.setattr(mood_worker, "_face_check", _ok)
    await mem_storage.put("tryon/her2.jpg", _png((400, 600)), "image/png")
    uid = await _user(sm, "+79000005021", face=True, photo="tryon/her2.jpg")
    await _profile(sm, uid)
    rec = Recording()
    await _build(api, sm, redis, mem_storage, uid, rec)
    await _build(api, sm, redis, mem_storage, uid, rec, trigger="rebuild")

    r = await api.delete("/style/profile", headers=_auth(uid))
    assert r.status_code == 204
    assert not [k for k in mem_storage.store if k.startswith("mood/")]
    assert await redis.smembers(mood_builds.DELETE_REQUESTS_KEY) == {"req-1", "req-2"}
    async with sm() as s:
        left = await s.scalar(select(func.count()).where(MoodBuild.user_id == uid))
    assert left == 0
    # «Сбросить → Собрать» лимит не обходит: две сборки уже потрачены.
    await _profile(sm, uid)
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["collage"] is None and state["gen_left"] == 0

    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)
    # Дальше проверяем удаление аккаунта, а не лимит: нужна ещё одна сборка.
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
    assert not [k for k in mem_storage.store if k.startswith("mood/")]
    assert await redis.smembers(mood_builds.DELETE_REQUESTS_KEY) == {"req-1"}
    async with sm() as s:
        left = await s.scalar(select(func.count()).where(MoodBuild.user_id == uid))
    assert left == 0


async def test_face_consent_grant_and_revoke(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok(*_a: Any) -> str | None:
        return None

    monkeypatch.setattr(mood_worker, "_face_check", _ok)
    await mem_storage.put("tryon/her3.jpg", _png((400, 600)), "image/png")
    uid = await _user(sm, "+79000005022", photo="tryon/her3.jpg")
    await _profile(sm, uid)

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
    assert await redis.smembers(mood_builds.DELETE_REQUESTS_KEY) == {"req-1"}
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
    assert got["collage"]["face"] is False
    assert all(ref.url is None for ref in rec.calls[0].refs)


# ── шеринг, жалобы, CRM ───────────────────────────────────────────────────────────────────────


async def test_share_mood_renders_story_and_caches(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000005030")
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
    uid = await _user(sm, "+79000005031")
    other = await _user(sm, "+79000005032")
    mod = await _user(sm, "+79000005033", moderator=True)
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
    assert ready.title == "Мудборд готов" and failed.title == "Мудборд не собрался"
    for t in (ready.title, ready.body, failed.title, failed.body):
        assert "—" not in t

    ok = analytics.check_client_props("client:mood_rebuild", {"trigger": "meh", "reason": "not_me"})
    assert ok[2] is None
    bad = analytics.check_client_props("client:mood_consent", {"choice": "maybe"})
    assert bad[2] == "schema_bad_value"
    assert "mood_build_done" in analytics.SERVER_ACTOR_EVENTS
    assert "mood" in money_monthly.FEATURE_KEYS


async def test_paid_plans_rebuild_weekly(sm: SM) -> None:
    """Владелец 23.10: мудборд Basic — 1 пересборка в неделю, Pro — 3; окно — неделя внутри
    оплаченного периода, последняя неделя обрезана концом периода."""
    from app.models.new_accent import AccessPeriod

    now = datetime.now(UTC)
    for phone, plan, limit in (("+79000005101", "basic", 1), ("+79000005102", "pro", 3)):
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
        assert w.key == f"p{pid}-w7-1" and w.limit == limit
        assert w.end is not None and abs((w.end - (now + timedelta(days=4))).total_seconds()) < 5
