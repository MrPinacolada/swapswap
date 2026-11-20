"""Деньги мудборда v4 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 5).

Держит: тройка входа — грант номера, удаление аккаунта и повторный вход её не возвращают; пересборка
бесплатной — окно 90 дней по номеру; 2 из 3 засчитано, 0–1 — нет; на человека — 2 тройки и $1.5 в
сутки; на сервис — с 80 % бесплатные ждут (платные идут), со 100 % — «недоступно»; сигнал в бот
один раз на порог 70 % и 100 %; отложенную пускает крон, ждавшую дольше суток — снимает; демо сторов
в счёт расхода не идёт.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_mood_collage import DRAW_SPEND, Recording, _auth, _build, _ctx, _profile, _start, _user

from app.core.config import get_settings
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod, MoodBuild
from app.models.user import User
from app.services import account_service, free_grants
from app.services.mood import builds as mood_builds
from app.services.mood import consts as mood_consts
from app.services.mood.provider import ImageError
from app.services.storage import MemoryStorageProvider
from app.workers import mood as mood_worker

SM = async_sessionmaker[AsyncSession]
CAP = mood_consts.USD_PER_DAY * 1_000_000


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "mood_collage_enabled", True)
    monkeypatch.setattr(s, "mood_image_provider", "stub")


@pytest.fixture
def salted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "phone_hash_salt", "test-salt-mood-money")


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(mood_builds.usd_day_key())
    yield r
    await r.delete(mood_builds.usd_day_key(), mood_builds.DELETE_REQUESTS_KEY)
    await r.aclose()


@pytest.fixture
def queued(api: httpx.AsyncClient) -> list[int]:
    from app.api.deps import get_mood_build_enqueuer
    from app.main import app

    got: list[int] = []

    async def _enqueue(build_id: int) -> None:
        got.append(build_id)

    app.dependency_overrides[get_mood_build_enqueuer] = lambda: _enqueue
    return got


@pytest.fixture
def ops(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    got: list[dict[str, Any]] = []
    seen: set[str] = set()

    async def _send(*_a: object, **kw: Any) -> int:
        # Как настоящий `ops_notify.send`: повтор с тем же ключом — молчит.
        key = f"{kw['event']}:{kw['entity_id']}"
        if key in seen:
            return 0
        seen.add(key)
        got.append(kw)
        return 1

    monkeypatch.setattr(mood_worker.ops_notify, "send", _send)
    return got


async def _pro(sm: SM, uid: int) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="pro",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="payment",
            )
        )


async def _left(api: httpx.AsyncClient, uid: int) -> int:
    return int((await api.get("/style/collage", headers=_auth(uid))).json()["gen_left"])


async def test_entry_triple_and_rebuild_window_live_on_the_phone(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
    salted: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.core.redis as core_redis

    monkeypatch.setattr(core_redis, "redis", redis)
    phone = "+79000008001"
    uid = await _user(sm, phone)
    await _profile(sm, uid)
    assert await _left(api, uid) == 2  # тройка входа + пересборка за 90 дней
    first = await _build(api, sm, redis, mem_storage, uid)
    assert first["gen_left"] == 1
    async with sm() as s:
        assert await free_grants.was_granted(s, get_settings(), phone=phone, kind="mood")

    # Удалила аккаунт и вошла тем же номером: тройки входа нет, пересборка окна — та же одна.
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(phone="+70000000000"))
    again = await _user(sm, phone)
    await _profile(sm, again)
    assert await _left(api, again) == 1
    second = await _build(api, sm, redis, mem_storage, again, trigger="rebuild")
    assert second["gen_left"] == 0
    # И третий аккаунт того же номера в том же окне — ноль, а не свежие 90 дней.
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == again).values(phone="+70000000001"))
    third = await _user(sm, phone)
    await _profile(sm, third)
    assert await _left(api, third) == 0
    r = await _start(api, third, trigger="rebuild")
    assert (r.status_code, r.json()["error"]) == (429, "mood_gen_limit")


async def test_only_two_or_three_ready_boards_spend_a_triple(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000008002")
    await _profile(sm, uid)
    one = Recording(draw_errors={2: [ImageError("refused")], 3: [ImageError("refused")]})
    got = await _build(api, sm, redis, mem_storage, uid, one)
    assert got["collage"]["status"] == "failed" and got["gen_left"] == 2
    two = Recording(draw_errors={3: [ImageError("refused"), ImageError("refused")]})
    got = await _build(api, sm, redis, mem_storage, uid, two)
    assert got["collage"]["status"] == "done" and got["gen_left"] == 1


async def test_person_caps_two_triples_and_a_dollar_and_a_half_a_day(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    pro = await _user(sm, "+79000008003")
    await _profile(sm, pro)
    await _pro(sm, pro)
    async with sm() as s, s.begin():
        for _ in range(mood_consts.BUILDS_PER_USER_DAY):
            s.add(
                FeatureUsage(
                    feature="mood_build", user_id=pro, calls=0, part="mood", period_key="x"
                )
            )
    r = await _start(api, pro)
    assert (r.status_code, r.json()["error"]) == (429, "mood_day_limit")

    spender = await _user(sm, "+79000008004")
    await _profile(sm, spender)
    async with sm() as s, s.begin():
        # Оплаченный брак тоже в счёт: 20 картинок без результата по $0.075.
        for _ in range(20):
            s.add(
                FeatureUsage(
                    feature="mood_img", user_id=spender, calls=1, part="mood", cost_usd_micro=75_000
                )
            )
    r = await _start(api, spender)
    assert (r.status_code, r.json()["error"]) == (503, "mood_unavailable")
    assert queued == []


async def test_eighty_percent_defers_free_and_lets_paid_through(
    api: httpx.AsyncClient, sm: SM, redis: Redis, queued: list[int]
) -> None:
    await redis.set(mood_builds.usd_day_key(), int(CAP * 0.85))
    free = await _user(sm, "+79000008005")
    await _profile(sm, free)
    r = await _start(api, free)
    assert r.status_code == 202 and (r.json()["status"], r.json()["step"]) == (
        "queued",
        mood_builds.DEFERRED,
    )
    paid = await _user(sm, "+79000008006")
    await _profile(sm, paid)
    await _pro(sm, paid)
    r2 = await _start(api, paid)
    assert r2.status_code == 202 and r2.json()["step"] is None
    assert queued == [r2.json()["build_id"]]  # отложенная бесплатная в очередь не встала

    await redis.set(mood_builds.usd_day_key(), CAP)
    for uid in (free, paid):
        other = await _user(sm, f"+7900000801{uid % 10}")
        await _profile(sm, other)
        if uid == paid:
            await _pro(sm, other)
        r = await _start(api, other)
        assert (r.status_code, r.json()["error"]) == (503, "mood_unavailable")


async def test_worker_defers_a_free_build_claimed_over_the_line(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79000008007")
    await _profile(sm, uid)
    r = await _start(api, uid)
    build_id = r.json()["build_id"]
    await redis.set(mood_builds.usd_day_key(), int(CAP * 0.9))  # расход вырос, пока ждала
    rec = Recording()
    await mood_worker.run_mood_build(_ctx(sm, redis, mem_storage, rec), build_id)
    async with sm() as s:
        b = await s.get(MoodBuild, build_id)
    assert b is not None and (b.status, b.step) == ("queued", mood_builds.DEFERRED)
    assert rec.plans == []  # ни цента


async def test_cron_resumes_deferred_below_the_line_and_drops_the_stale(
    sm: SM, redis: Redis
) -> None:
    uid = await _user(sm, "+79000008008")
    old_uid = await _user(sm, "+79000008009")
    async with sm() as s, s.begin():
        fresh = MoodBuild(
            user_id=uid, req_id="defer-1", trigger="first", status="queued", step="deferred"
        )
        stale = MoodBuild(
            user_id=old_uid,
            req_id="defer-2",
            trigger="first",
            status="queued",
            step="deferred",
            created_at=datetime.now(UTC) - timedelta(seconds=mood_consts.DEFER_MAX_SEC + 60),
        )
        s.add_all([fresh, stale])
        await s.flush()
        ids = (fresh.id, stale.id)
    sent: list[tuple[int, str]] = []

    async def _enqueue(build_id: int, *, resume: str | None = None) -> None:
        sent.append((build_id, resume or ""))

    ctx = {"sm": sm, "app_redis": redis, "mood_enqueue": _enqueue}
    await redis.set(mood_builds.usd_day_key(), int(CAP * 0.85))
    assert await mood_worker.resume_mood_deferred(ctx) == 0  # всё ещё у потолка — ждёт
    await redis.set(mood_builds.usd_day_key(), int(CAP * 0.5))
    assert await mood_worker.resume_mood_deferred(ctx) == 1
    assert [b for b, _ in sent] == [ids[0]] and sent[0][1].startswith("r")
    async with sm() as s:
        rows = {b.id: b for b in await s.scalars(select(MoodBuild).where(MoodBuild.id.in_(ids)))}
    assert (rows[ids[0]].status, rows[ids[0]].step) == ("queued", None)
    assert rows[ids[0]].started_at is not None  # срок очереди свипа — от пуска
    assert (rows[ids[1]].status, rows[ids[1]].error) == ("failed", "timeout")
    # Пущенная не попадает под свип сразу, хотя заведена давно.
    assert await mood_worker.sweep_mood_stale({"sm": sm}) == 0


async def test_owner_gets_one_signal_per_threshold(
    sm: SM, redis: Redis, ops: list[dict[str, Any]]
) -> None:
    s = get_settings()
    await mood_worker._spend(sm, redis, s, int(CAP * 0.69))
    assert ops == []
    await mood_worker._spend(sm, redis, s, int(CAP * 0.02))  # пересекли 70 %
    await mood_worker._spend(sm, redis, s, int(CAP * 0.05))  # всё ещё между порогами
    assert [o["payload"]["reason"] for o in ops] == ["cap_near"]
    assert ops[0]["payload"]["share"] == 70
    await mood_worker._spend(sm, redis, s, int(CAP * 0.30))  # пересекли 100 %
    await mood_worker._spend(sm, redis, s, int(CAP * 0.10))
    assert [o["payload"]["reason"] for o in ops] == ["cap_near", "daily_cap"]
    # Демо сторов в счёт расхода пользователей не идёт.
    before = int(await redis.get(mood_builds.usd_day_key()))
    await mood_worker._spend(sm, redis, s, 500_000, demo=True)
    assert int(await redis.get(mood_builds.usd_day_key())) == before


async def test_paid_spend_is_recorded_per_board(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Redis,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    """Расход тройки — в суточный счёт сервиса по факту, картинка за картинкой."""
    uid = await _user(sm, "+79000008010")
    await _profile(sm, uid)
    await _build(api, sm, redis, mem_storage, uid)
    per_board = DRAW_SPEND.usd_micro
    assert int(await redis.get(mood_builds.usd_day_key())) == 11_000 + 3 * per_board
