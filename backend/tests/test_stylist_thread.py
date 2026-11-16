"""Волна 4, шаг 1 (`18-wave4-spec.md`): переписка с Нитью — отправка, лимиты, повтор, очистка."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_stylist_answer_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import StylistMemory, StylistMessage
from app.models.user import User
from app.services import entitlements_view
from app.services.stylist import check, quota, texts

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _cid() -> str:
    return uuid.uuid4().hex


@pytest.fixture
def queued(api: httpx.AsyncClient) -> Iterator[list[int]]:
    """Очередь ответов Нити — список id, без настоящего ARQ."""
    got: list[int] = []

    async def _enqueue(answer_id: int) -> None:
        got.append(answer_id)

    app.dependency_overrides[get_stylist_answer_enqueuer] = lambda: _enqueue
    yield got


async def _user(sm: SM, phone: str, *, consent: bool = True) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", trans_border_consent=consent)
        s.add(u)
        await s.flush()
        return u.id


async def _send(api: httpx.AsyncClient, uid: int, **body: object) -> httpx.Response:
    payload = {"client_msg_id": body.pop("client_msg_id", _cid()), **body}
    return await api.post("/stylist/messages", json=payload, headers=_auth(uid))


async def _finish(sm: SM, answer_id: int) -> None:
    """Ответ готов — «один в работе» снят (как сделал бы воркер)."""
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        row.status = "done"


async def test_send_creates_pair_and_enqueues_once(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79990400002")
    cid = _cid()
    r = await _send(api, uid, client_msg_id=cid, text="Что надеть завтра на выставку?")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["question"]["author"] == "user" and body["question"]["status"] == "done"
    assert body["answer"]["author"] == "nit" and body["answer"]["status"] == "queued"
    assert body["answer"]["reply_to"] == body["question"]["id"]
    assert queued == [body["answer"]["id"]]

    again = await _send(api, uid, client_msg_id=cid, text="Что надеть завтра на выставку?")
    assert again.status_code == 200
    assert again.json()["answer"]["id"] == body["answer"]["id"]
    assert queued == [body["answer"]["id"]]  # повтор не ставит второй ответ

    other = await _send(api, uid, client_msg_id=cid, text="А на свидание?")
    assert other.status_code == 409 and other.json()["error"] == "stylist_conflict"


async def test_one_answer_in_flight(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79990400003")
    first = await _send(api, uid, text="Что надеть завтра?")
    assert first.status_code == 202
    busy = await _send(api, uid, text="А послезавтра?")
    assert busy.status_code == 409 and busy.json()["error"] == "stylist_busy"
    await _finish(sm, first.json()["answer"]["id"])
    assert (await _send(api, uid, text="А послезавтра?")).status_code == 202


async def test_consent_off_is_403_without_rows(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79990400004", consent=False)
    r = await _send(api, uid, text="Что надеть?")
    assert r.status_code == 403 and r.json()["error"] == "stylist_consent"
    async with sm() as s:
        n = await s.scalar(select(func.count()).where(StylistMessage.user_id == uid))
    assert n == 0 and queued == []
    # Переписку читать можно: она хранится у нас.
    t = await api.get("/stylist/thread", headers=_auth(uid))
    assert t.status_code == 200 and t.json()["consent"] is False


async def test_bad_questions(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79990400005")
    assert (await _send(api, uid)).status_code == 422
    both = await _send(api, uid, text="привет", chip_id="ask_tomorrow")
    assert both.status_code == 422
    unknown = await _send(api, uid, chip_id="ask_free_lunch")
    assert unknown.status_code == 422
    # Уточнять нечего: ответов с образами ещё нет.
    refine = await _send(api, uid, chip_id="more")
    assert refine.status_code == 422


async def test_context_must_be_hers(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    owner = await _user(sm, "+79990400006")
    stranger = await _user(sm, "+79990400007")
    async with sm() as s, s.begin():
        look = Look(user_id=owner, kind="daily")
        s.add(look)
        await s.flush()
        look_id = look.id
    r = await _send(api, stranger, text="Чем заменить?", context={"kind": "look", "id": look_id})
    assert r.status_code == 404
    ok = await _send(api, owner, text="Чем заменить?", context={"kind": "look", "id": look_id})
    assert ok.status_code == 202
    assert ok.json()["question"]["context"]["label"] == "Про образ на сегодня"


async def test_free_limit_refuses_without_writing_or_model(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79990400008")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        assert q.left == 5
        for n in range(5):
            await quota.count_answer(s, user_id=uid, answer_id=10_000 + n, q=q)
    r = await _send(api, uid, text="Что надеть?")
    # D-189: без пузыря и модели, код ошибки открывает экран доступа, текст остаётся в поле.
    assert r.status_code == 429 and r.json()["error"] == "stylist_limit"
    assert queued == []
    async with sm() as s:
        assert not (
            await s.scalars(select(StylistMessage).where(StylistMessage.user_id == uid))
        ).all()
    # Кризисный текст и без остатка получает свой ответ, а не «ответы закончились» (гейт 26.10).
    sent = await _send(api, uid, text="Не хочу жить")
    assert sent.status_code == 202, sent.text
    crisis = sent.json()["answer"]
    assert crisis["status"] == "done" and crisis["text"] == texts.REFUSALS["crisis"]
    # Быстрые вопросы работают и после лимита.
    chip = await _send(api, uid, chip_id="ask_tomorrow")
    assert chip.status_code == 202 and chip.json()["answer"]["status"] == "queued"


async def test_basic_without_answers_goes_to_paywall(sm: SM, api: httpx.AsyncClient) -> None:
    """Basic: 15 живых ответов в сутки (владелец 15.11), без остатка — тот же отказ с `details`."""
    from datetime import UTC, datetime, timedelta

    from app.models.new_accent import AccessPeriod

    uid = await _user(sm, "+79990400030")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="basic",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="payment",
            )
        )
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        assert q.plan == "basic" and q.left == 15
        assert q.period_key.startswith("d") and q.period_end is not None
        for n in range(15):
            await quota.count_answer(s, user_id=uid, answer_id=20_000 + n, q=q)
    r = await _send(api, uid, text="Что надеть?")
    assert r.status_code == 429 and r.json()["error"] == "stylist_limit"
    details = r.json()["details"]
    assert details["part"] == "stylist" and details["plan"] == "basic"
    assert datetime.fromisoformat(details["reset_at"]) > now
    assert datetime.fromisoformat(details["reset_at"]) <= now + timedelta(hours=24)


async def test_free_limit_is_daily_and_hit_is_logged_once(sm: SM, api: httpx.AsyncClient) -> None:
    """Шаг 2 SPEC-0-1: 5 в местные сутки, вчерашние не считаются; `limit_hit` — раз в сутки."""
    from datetime import UTC, datetime, timedelta

    from app.models.analytics_event import AnalyticsEvent
    from app.services import entitlements

    uid = await _user(sm, "+79990400031")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        assert q.plan == "free" and q.left == 5
        # Вчерашние сутки исчерпаны: на сегодня это не влияет.
        old_day = entitlements.stylist_day(None, now - timedelta(days=2))
        yday = quota.Quota("free", f"d{old_day:%Y%m%d}", 0, None)
        for n in range(5):
            await quota.count_answer(s, user_id=uid, answer_id=30_000 + n, q=yday)
    async with sm() as s, s.begin():
        await s.execute(
            FeatureUsage.__table__.update()
            .where(FeatureUsage.user_id == uid)
            .values(created_at=now - timedelta(days=2))
        )
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        assert q.left == 5
        for n in range(5):
            await quota.count_answer(s, user_id=uid, answer_id=31_000 + n, q=q)
    for _ in range(2):
        r = await _send(api, uid, text="Что надеть?")
        assert r.status_code == 429 and r.json()["error"] == "stylist_limit"
    async with sm() as s:
        hits = await s.scalar(select(func.count()).where(AnalyticsEvent.event_type == "limit_hit"))
    assert hits == 1


async def test_city_switch_cannot_double_the_day(sm: SM) -> None:
    """Смена города сдвигает сутки, но за 24 часа не больше двух суточных лимитов."""
    uid = await _user(sm, "+79990400032")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        today = await quota.quota(s, user)
        for n in range(10):  # 5 «сегодня» и 5 в другом ключе суток, все за последние часы
            key = today.period_key if n < 5 else "d19990101"
            await quota.count_answer(
                s, user_id=uid, answer_id=32_000 + n, q=quota.Quota("free", key, 5, None)
            )
        user.city = "Владивосток"
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        assert (await quota.quota(s, user)).left == 0


async def test_count_answer_once_and_clear_keeps_quota(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    uid = await _user(sm, "+79990400009")
    r = await _send(api, uid, text="Что надеть?")
    answer_id = r.json()["answer"]["id"]
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        await quota.count_answer(s, user_id=uid, answer_id=answer_id, q=q)
        await quota.count_answer(s, user_id=uid, answer_id=answer_id, q=q)  # повтор задачи
        s.add(StylistMemory(user_id=uid, summary="любит молочный"))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        assert (await quota.quota(s, user)).left == 4
        rows = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
        assert rows == 1

    cleared = await api.delete("/stylist/thread", headers=_auth(uid))
    assert cleared.status_code == 204
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        assert await s.scalar(select(func.count()).where(StylistMessage.user_id == uid)) == 0
        assert await s.get(StylistMemory, uid) is None
        # «Очистить» не возвращает потраченные ответы (блокер 1 гейта).
        assert (await quota.quota(s, user)).left == 4


async def test_entitlements_stylist_left_reads_feature_usage(sm: SM) -> None:
    uid = await _user(sm, "+79990400010")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        await quota.count_answer(s, user_id=uid, answer_id=20_001, q=q)
        # Готовый ответ в треде без строки журнала (отказ, чип) лимит не тратит.
        s.add(StylistMessage(user_id=uid, author_kind="nit", kind="system", status="done"))
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s:
            user = await s.get(User, uid)
            assert user is not None
            features = await entitlements_view.build(s, r, sm, get_settings(), user)
    finally:
        await r.aclose()
    assert features.stylist_left == 4


async def test_retry_only_failed(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79990400011")
    r = await _send(api, uid, text="Что надеть?")
    answer_id = r.json()["answer"]["id"]
    early = await api.post(f"/stylist/messages/{answer_id}/retry", headers=_auth(uid))
    assert early.status_code == 409
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        row.status = "failed"
        row.payload = {**(row.payload or {}), "failure": "timeout"}
    again = await api.post(f"/stylist/messages/{answer_id}/retry", headers=_auth(uid))
    assert again.status_code == 200
    assert again.json()["status"] == "queued" and again.json()["failure"] is None
    assert queued == [answer_id, answer_id]
    stranger = await _user(sm, "+79990400012")
    assert (
        await api.post(f"/stylist/messages/{answer_id}/retry", headers=_auth(stranger))
    ).status_code == 404


async def test_thread_pages(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79990400013")
    async with sm() as s, s.begin():
        for n in range(7):
            s.add(
                StylistMessage(
                    user_id=uid, author_kind="user", kind="text", status="done", text=f"q{n}"
                )
            )
    first = (await api.get("/stylist/thread?limit=3", headers=_auth(uid))).json()
    assert [m["text"] for m in first["messages"]] == ["q4", "q5", "q6"] and first["has_more"]
    oldest = first["messages"][0]["id"]
    second = (
        await api.get(f"/stylist/thread?limit=3&before_id={oldest}", headers=_auth(uid))
    ).json()
    assert [m["text"] for m in second["messages"]] == ["q1", "q2", "q3"]
    newest = first["messages"][-1]["id"]
    tail = (await api.get(f"/stylist/thread?after_id={newest}", headers=_auth(uid))).json()
    assert tail["messages"] == []
    assert first["quota"]["left"] == 5 and first["available"] is True


async def test_prod_without_live_provider_answers_unavailable(
    api: httpx.AsyncClient,
    sm: SM,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "stylist_provider", "stub")
    uid = await _user(sm, "+79990400014")
    r = await _send(api, uid, text="Что надеть?")
    assert r.status_code == 202
    assert r.json()["answer"]["status"] == "failed"
    assert r.json()["answer"]["failure"] == "unavailable"
    assert queued == []


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Привет", "greeting"),
        ("привет!", "greeting"),
        ("Привет, Нить)", "greeting"),
        ("Добрый вечер", "greeting"),
        ("Спасибо большое!", "thanks"),
        ("спс", "thanks"),
        ("Привет, что надеть на свадьбу?", None),
        ("Спасибо, а ещё варианты?", None),
        ("Что надеть?", None),
    ],
)
def test_small_talk_is_only_a_whole_message(text: str, kind: str | None) -> None:
    assert check.small_talk(text) == kind


async def test_greeting_answers_at_once_without_model_or_quota(
    api: httpx.AsyncClient, sm: SM, queued: list[int]
) -> None:
    """Владелец 05.11: на «Привет» обычный ответ без модели, и даже когда ответы кончились."""
    uid = await _user(sm, "+79990400031")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        for n in range(5):
            await quota.count_answer(s, user_id=uid, answer_id=30_000 + n, q=q)
    r = await _send(api, uid, text="Привет!")
    assert r.status_code == 202, r.text
    answer = r.json()["answer"]
    assert answer["status"] == "done" and answer["text"] == texts.SMALL_TALK["greeting"]
    assert answer["chips"]
    assert queued == []
