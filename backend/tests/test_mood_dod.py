"""Регресс находок гейтов волны 5 (tester + security-reviewer 22.10–26.10) на мудборде v4.

Каждый тест — проба гейта, которая была красной и остаётся в силе после перехода на OpenAI:
- её фото: отзыв согласия посреди сборки, журнал вызовов с её фото для просьбы об удалении;
- потолки расхода, логи;
- удаление аккаунта, «устаревший» результат, «Деньги»;
- мудборд из жалобы, шеринг после «Сбросить», свип и семафор, метка ИИ, CRM.
Пробы снятого (проверка снимка Haiku, Higgsfield, текст коллажа) ушли вместе с кодом 19.11.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_analytics_v2 import _prod_settings
from test_mood_collage import (
    Recording,
    _auth,
    _build,
    _photos,
    _profile,
    _start,
    _user,
)

from app.api.deps import get_mood_build_enqueuer
from app.core import logging_setup
from app.core.config import get_settings
from app.main import app
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import MoodBuild, MoodReport
from app.models.user import User
from app.services import account_service, body_photo_check, money_monthly
from app.services.fx import FxRate
from app.services.mood import builds as mood_builds
from app.services.mood import consts as mood_consts
from app.services.mood.provider import BoardResult, ImageError, Photo, Turn, make_provider
from app.services.storage import MemoryStorageProvider, cache_control_for
from app.workers import mood as mood_worker

SM = async_sessionmaker[AsyncSession]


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


async def _her(sm: SM, mem: MemoryStorageProvider, phone: str) -> int:
    uid = await _user(sm, phone, face=True)
    await _profile(sm, uid, photos=await _photos(mem, uid, ["face1"]))
    return uid


async def _revoke(sm: SM, uid: int) -> None:
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(mood_face_consent=False))


async def _row(sm: SM, build_id: int) -> MoodBuild:
    async with sm() as s:
        row = await s.get(MoodBuild, build_id)
    assert row is not None
    return row


# ── её фото: проверка, согласие, получатель (security H-1, H-2, M-6) ──────────────────────────


def test_face_reason_is_parsed_only_in_face_mode() -> None:
    payload = {"ok": False, "reasons": ["face"], "boxes": []}
    assert body_photo_check.parse(payload).reasons == ()
    assert body_photo_check.parse(payload, body_photo_check.FACE_REASONS).reasons == ("face",)


async def test_trans_border_revoke_mid_build_also_cuts_photo(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    """Цель `mood_face` требует и трансграничного согласия — его отзыв тоже отрезает (N2)."""
    uid = await _her(sm, mem_storage, "+79000006006")

    async def _off() -> None:
        async with sm() as s, s.begin():
            await s.execute(update(User).where(User.id == uid).values(trans_border_consent=False))

    rec = Recording(on_plan=_off)
    await _build(api, sm, redis, mem_storage, uid, rec)
    assert len(rec.plans[0][0]) == 1 and all(d[1] == [] for d in rec.draws)
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)


async def test_revoke_while_drawing_queues_delete_request_at_once(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _her(sm, mem_storage, "+79000006003")

    class RevokeInDraw(Recording):
        async def draw(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> BoardResult:
            res = await super().draw(photos, turns)
            if len(self.draws) == 1:
                await _revoke(sm, uid)  # отозвала, пока первая картинка шла у провайдера
            return res

    rec = RevokeInDraw()
    await _build(api, sm, redis, mem_storage, uid, rec)
    # Ответ с её фото, пришедший после отзыва, — в просьбу об удалении сразу; остальные
    # картинки (стартовали через 4 с) уже без фото.
    queued_ids = await redis.smembers(mood_builds.DELETE_REQUESTS_KEY)
    assert "resp-1-1" in queued_ids
    assert [len(p) for _n, p, _t in rec.draws[1:]] == [0, 0]
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)


# ── журнал задач с её фото (tester M-4, security M-4) ────────────────────────────────────────


async def test_every_task_with_her_photo_is_journaled(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _her(sm, mem_storage, "+79000006005")
    refused = ImageError("refused", charged=True, response_id="r-refused")
    failed = await _build(api, sm, redis, mem_storage, uid, Recording(plan_error=refused))
    assert failed["collage"]["status"] == "failed"
    row = await _row(sm, failed["collage"]["build_id"])
    assert row.face_used is True and row.face_request_ids == ["r-refused"]

    done = await _build(api, sm, redis, mem_storage, uid, Recording(), trigger="rebuild")
    ids = (await _row(sm, done["collage"]["build_id"])).face_request_ids
    # Замысел и три картинки (порядок второй и третьей в параллели не задан).
    assert (
        len(ids) == 4
        and "resp-plan" in ids
        and {i[:7] for i in ids}
        == {
            "resp-pl",
            "resp-1-",
            "resp-2-",
            "resp-3-",
        }
    )

    r = await api.post("/users/me/mood-face-consent", json={"granted": False}, headers=_auth(uid))
    assert r.status_code == 200
    assert await redis.smembers(mood_builds.DELETE_REQUESTS_KEY) == {"r-refused", *ids}
    await redis.delete(mood_builds.DELETE_REQUESTS_KEY)


# ── потолки расхода (security M-1, M-2) ───────────────────────────────────────────────────────


async def test_person_daily_cap_counts_paid_failures(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79000006010")
    await _profile(sm, uid)
    async with sm() as s, s.begin():
        for _ in range(mood_consts.GEN_PER_USER_DAY):
            s.add(
                FeatureUsage(
                    feature="mood_gen",
                    user_id=uid,
                    calls=1,
                    provider="openai",
                    model=mood_consts.TEXT_MODEL,
                    part="mood",
                    cost_usd_micro=75_000,
                )
            )
    r = await _start(api, uid)
    assert (r.status_code, r.json()["error"]) == (503, "mood_unavailable")
    assert queued == []


# ── логи (security M-3, M-7) ──────────────────────────────────────────────────────────────────


def test_httpx_log_hides_file_paths_and_query_values() -> None:
    f = logging_setup._ScrubHttpxUrls(("s3.twcstorage.ru",))

    def line(url: str) -> str:
        rec = logging.LogRecord(
            "httpx",
            logging.INFO,
            __file__,
            1,
            'HTTP Request: %s %s "%s %d %s"',
            ("GET", httpx.URL(url), "HTTP/1.1", 200, "OK"),
            None,
        )
        f.filter(rec)
        return rec.getMessage()

    cdn = line("https://d3u0tzju9qaucj.cloudfront.net/out/abc123.png")
    assert cdn == 'HTTP Request: GET https://d3u0tzju9qaucj.cloudfront.net/… "HTTP/1.1 200 OK"'
    signed = line("https://s3.twcstorage.ru/b/mood-face/x.jpg?X-Amz-Signature=deadbeef")
    assert "mood-face" not in signed and "deadbeef" not in signed
    assert "X-Amz-Signature=*" in signed
    assert "/v1/responses" in line("https://api.openai.com/v1/responses")


def test_openai_key_is_masked_in_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "openai_api_key", "sk-proj-0123456789abcdef")
    assert "sk-proj-0123456789abcdef" in logging_setup._known_secrets()


# ── удаление аккаунта (security M-5, tester M-5) ──────────────────────────────────────────────


async def test_account_deletion_drops_face_consent(
    sm: SM, mem_storage: MemoryStorageProvider, redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.core.redis as core_redis

    monkeypatch.setattr(core_redis, "redis", redis)
    uid = await _user(sm, "+79000006020", face=True)
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    async with sm() as s:
        user = await s.get(User, uid)
    assert user is not None and user.mood_face_consent is None


async def test_unrecorded_finish_leaves_no_collage_behind(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Конец сборки не записался (дедлок с удалением аккаунта): картинка не остаётся ничьей."""

    async def _deadlock(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("deadlock detected")

    monkeypatch.setattr(mood_builds, "count", _deadlock)
    uid = await _user(sm, "+79000006021")
    await _profile(sm, uid)
    got = await _build(api, sm, redis, mem_storage, uid, Recording())
    assert (got["collage"]["status"], got["collage"]["error"]) == ("failed", "crash")
    assert not [k for k in mem_storage.store if k.startswith("mood/")]


# ── экран и «Деньги» (tester M-1, M-2, L-1, L-9) ─────────────────────────────────────────────


async def test_same_answers_do_not_make_moodboards_stale(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000006030")
    await _profile(sm, uid)
    # Ответы в том виде, в каком их хранит сервер, — до сборки.
    r = await api.put("/style/v4/answers", json={"r": {"T01": "mood"}}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    await _build(api, sm, redis, mem_storage, uid)
    # Тот же ответ ещё раз («изменить → Дальше» без правок) тройку не старит (сверка 25.10).
    r = await api.put("/style/v4/answers", json={"r": {"T01": "mood"}}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert (await api.get("/style/collage", headers=_auth(uid))).json()["collage"]["stale"] is False
    r = await api.put("/style/v4/answers", json={"r": {"T01": "yes"}}, headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert (await api.get("/style/collage", headers=_auth(uid))).json()["collage"]["stale"]


async def test_money_counts_mood_builds(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000006031")
    await _profile(sm, uid)
    await _build(api, sm, redis, mem_storage, uid, Recording())
    rate = FxRate(rate=100.0, source="override", at=None, markup_pct=0.0)
    async with sm() as s:
        grid = await money_monthly.features_grid(s, get_settings(), rate, months=1)
    mood = next(f for f in grid.features if f.key == "mood")
    assert mood.calls[-1] == 1 and (mood.rub[-1] or 0) > 0


async def test_stars_share_without_sign_is_409(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79000006032")
    r = await api.post("/style/share", json={"kind": "stars"}, headers=_auth(uid))
    assert (r.status_code, r.json()["error"]) == (409, "no_sign")


async def test_state_names_why_her_last_build_failed(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000006033")
    await _profile(sm, uid)
    done = await _build(api, sm, redis, mem_storage, uid)
    r = await _start(api, uid, trigger="rebuild")
    failed_id = r.json()["build_id"]
    await mood_worker.run_mood_build(
        {
            "sm": sm,
            "app_redis": redis,
            "storage": mem_storage,
            "mood_provider": Recording(plan_error=ImageError("refused")),
        },
        failed_id,
    )
    state = (await api.get("/style/collage", headers=_auth(uid))).json()
    assert state["collage"]["build_id"] == done["collage"]["build_id"]
    assert state["last_failed"] == {"build_id": failed_id, "error": "refused"}


# ── жалоба и шеринг после «Сбросить» (tester L-3, L-4; security L-2) ─────────────────────────


async def test_reset_keeps_reported_collage_and_drops_share(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000006040")
    await _profile(sm, uid)
    got = await _build(api, sm, redis, mem_storage, uid)
    build_id = got["collage"]["build_id"]
    collage_key = (await _row(sm, build_id)).collage_key
    share = (await api.post("/style/share", json={"kind": "mood"}, headers=_auth(uid))).json()
    share_key = share["url"].removeprefix("memory://")
    r = await api.post(
        "/style/collage/report",
        json={"build_id": build_id, "reason": "not_me"},
        headers=_auth(uid),
    )
    assert r.status_code == 204

    assert (await api.delete("/style/profile", headers=_auth(uid))).status_code == 204
    assert collage_key in mem_storage.store  # превью жалобы в CRM живёт срок жалобы
    assert share_key not in mem_storage.store  # картинка сторис — сразу

    async with sm() as s, s.begin():
        await s.execute(
            update(MoodReport)
            .where(MoodReport.build_id == build_id)
            .values(created_at=datetime.now(UTC) - timedelta(days=91))
        )
    async with sm() as s, s.begin():
        assert await mood_builds.sweep_reports(s, mem_storage) == 1
    assert collage_key not in mem_storage.store


async def test_account_deletion_takes_reported_collage_too(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пожаловалась, сбросила, удалила аккаунт: коллаж из жалобы не остаётся ничьим (N1)."""
    import app.core.redis as core_redis

    monkeypatch.setattr(core_redis, "redis", redis)
    uid = await _user(sm, "+79000006041")
    await _profile(sm, uid)
    got = await _build(api, sm, redis, mem_storage, uid)
    build_id = got["collage"]["build_id"]
    r = await api.post(
        "/style/collage/report",
        json={"build_id": build_id, "reason": "not_me"},
        headers=_auth(uid),
    )
    assert r.status_code == 204
    assert (await api.delete("/style/profile", headers=_auth(uid))).status_code == 204
    assert [k for k in mem_storage.store if k.startswith("mood/")]
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    assert not [k for k in mem_storage.store if k.startswith("mood/")]


# ── мелочи: кэш, семафор, ключ повтора, рейт-лимит, заглушка, свип (LOW) ─────────────────────


def test_mood_objects_are_not_cached_by_clients() -> None:
    for key in ("mood/1/2-ab.jpg", "mood-share/x.jpg", "mood-face/y.jpg", "moodboard/1/a.jpg"):
        assert cache_control_for(key) == "private, no-store"
    # Фото из вопросов Нити (гейт 26.10, LOW-3); Шкаф по-прежнему кэшируется навсегда.
    assert cache_control_for("stylist/1/abc.jpg") == "private, no-store"
    assert cache_control_for("wardrobe/abc.jpg").endswith("immutable")


async def test_slot_ttl_is_not_extended_by_traffic(redis: Redis) -> None:
    await redis.set(mood_worker.SLOTS_KEY, 0, ex=5)
    assert await mood_worker._slot(redis)
    assert 0 < await redis.ttl(mood_worker.SLOTS_KEY) <= 5
    await mood_worker._release(redis)


async def test_restore_has_rate_limit(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79000006050")
    await _profile(sm, uid)
    codes = []
    for _ in range(11):
        r = await api.post(
            "/style/collage/restore",
            json={"req_id": uuid.uuid4().hex[:16], "trigger": "rebuild"},
            headers=_auth(uid),
        )
        codes.append(r.status_code)
    assert 429 not in codes[:10] and codes[10] == 429


def test_stub_in_prod_is_no_provider() -> None:
    prod = _prod_settings(mood_collage_enabled=True, mood_image_provider="stub")
    assert make_provider(prod) is None


async def test_sweep_counts_from_start_for_live_build(sm: SM, redis: Redis) -> None:
    uid = await _user(sm, "+79000006051")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        row = MoodBuild(
            user_id=uid,
            req_id="sweep-dod-1",
            trigger="first",
            status="building",
            created_at=now - timedelta(minutes=10),
            started_at=now - timedelta(seconds=30),
        )
        s.add(row)
        await s.flush()
        build_id = row.id
    ctx = {"sm": sm, "app_redis": redis}
    assert await mood_worker.sweep_mood_stale(ctx) == 0
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodBuild)
            .where(MoodBuild.id == build_id)
            .values(started_at=now - timedelta(minutes=10))
        )
    assert await mood_worker.sweep_mood_stale(ctx) == 1
    assert (await _row(sm, build_id)).status == "failed"


# ── решения владельца 23.10: коллаж с лицом в CRM, метка ИИ ──────────────────────────────────


async def test_crm_shows_face_collage_only_to_superadmin(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _her(sm, mem_storage, "+79000006060")
    mod = await _user(sm, "+79000006061", moderator=True)
    boss = await _user(sm, "+79000006062", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", boss)
    got = await _build(api, sm, redis, mem_storage, uid, Recording())
    assert got["collage"]["face"] is True
    r = await api.post(
        "/style/collage/report",
        json={"build_id": got["collage"]["build_id"], "reason": "not_me"},
        headers=_auth(uid),
    )
    assert r.status_code == 204

    seen = (await api.get("/admin/mood-reports", headers=_auth(mod))).json()["items"][0]
    assert (seen["face_used"], seen["image_hidden"], seen["image_url"]) == (True, True, None)
    report_id = seen["id"]
    r = await api.post(
        f"/admin/mood-reports/{report_id}/resolve",
        json={"status": "reviewed", "note": None},
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["image_url"] is None

    boss_view = (await api.get("/admin/mood-reports?status=reviewed", headers=_auth(boss))).json()
    item = boss_view["items"][0]
    assert item["image_hidden"] is False and item["image_url"].startswith("memory://mood/")


async def test_collage_and_story_carry_ai_marker(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    import io

    from PIL import Image

    uid = await _user(sm, "+79000006063")
    await _profile(sm, uid)
    got = await _build(api, sm, redis, mem_storage, uid)
    collage = mem_storage.store[got["collage"]["image_url"].removeprefix("memory://")]
    share = (await api.post("/style/share", json={"kind": "mood"}, headers=_auth(uid))).json()
    story = mem_storage.store[share["url"].removeprefix("memory://")]
    for blob, kind in (
        (collage, b"/trainedAlgorithmicMedia<"),
        (story, b"compositeWithTrainedAlgorithmicMedia"),
    ):
        with Image.open(io.BytesIO(blob)) as im:
            xmp = im.info.get("xmp") or b""
            assert kind in (xmp if isinstance(xmp, bytes) else xmp.encode())
            assert not dict(im.getexif())


def test_payment_trigger_from_a_future_build_is_dropped_not_rejected() -> None:
    from app.schemas.billing import PaymentCreateIn

    assert PaymentCreateIn(product_key="basic_30", trigger="new_screen").trigger is None
    assert PaymentCreateIn(product_key="basic_30", trigger="wall").trigger == "wall"
