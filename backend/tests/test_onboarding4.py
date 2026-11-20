"""Вход v4 — мудборд теста 4 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 4).

Держит: шаги v4 — только клиенту `flow=4`; клиент без него получает закрытый вход; посреди входа 3
или колоды — v4 со стилей, пройденный вход не открывается; анкета вперёд и назад, дальше стилей —
только с 28 ответами; убитое приложение возвращается на тот же шаг; `photo → boards` ставит
тройку (с её фото или без), сбой постановки — причина в состоянии; тройка готова — Нить спрашивает
сама и один раз; «Дальше» без тройки — Нить по анкете; первый образ — один раз по гранту номера;
фото по слотам — только с согласием; годное фото в рост становится фото для примерки.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fakeredis.aioredis import FakeRedis
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_mood_collage import Recording, _ctx
from test_style_v4 import P01

from app.api.deps import (
    get_mood_build_enqueuer,
    get_stylist_answer_enqueuer,
    get_tryon_saved_enqueuer,
)
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.analytics_event import AnalyticsEvent
from app.models.new_accent import MoodBuild, StyleProfile, StylistMessage
from app.models.user import User
from app.services import free_grants, onboarding2_service, onboarding3
from app.services.mood import consts as mood_consts
from app.services.storage import MemoryStorageProvider
from app.services.stylist import on_me
from app.workers import mood as mood_worker

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _noop(*_a: Any) -> None:
    return None


@pytest.fixture
def queues(api: httpx.AsyncClient) -> dict[str, list[int]]:
    got: dict[str, list[int]] = {"answers": [], "builds": []}

    async def _answer(answer_id: int) -> None:
        got["answers"].append(answer_id)

    async def _build(build_id: int) -> None:
        got["builds"].append(build_id)

    app.dependency_overrides[get_stylist_answer_enqueuer] = lambda: _answer
    app.dependency_overrides[get_tryon_saved_enqueuer] = lambda: _noop
    app.dependency_overrides[get_mood_build_enqueuer] = lambda: _build
    return got


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "phone_hash_salt", "salt-onboarding4")
    monkeypatch.setattr(s, "mood_collage_enabled", True)
    monkeypatch.setattr(s, "mood_image_provider", "stub")


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    kw.setdefault("trans_border_consent", True)
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            city="Казань",
            consent_version=get_settings().consent_version,
            consent_given_at=datetime.now(UTC),
            **kw,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _state(sm: SM, uid: int) -> dict[str, Any]:
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        return onboarding2_service.state_of(user)


async def _get(api: httpx.AsyncClient, uid: int, flow: int | None = 4) -> dict[str, Any]:
    q = f"?flow={flow}" if flow else ""
    return dict((await api.get(f"/onboarding/state{q}", headers=_auth(uid))).json())


async def _put(api: httpx.AsyncClient, uid: int, step: str, **kw: Any) -> int:
    r = await api.put("/onboarding/state", json={"step": step, **kw}, headers=_auth(uid))
    return r.status_code


async def _answers(api: httpx.AsyncClient, uid: int) -> None:
    """Все 28 стилей отвечены — как прошла их на телефоне."""
    r = await api.put(
        "/style/v4/answers",
        json={"order": P01["order"], "r": P01["r"], "lim": P01["lim"]},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text


async def _to_photo(api: httpx.AsyncClient, uid: int) -> None:
    await _get(api, uid)
    await _answers(api, uid)
    for step in ("about", "limits", "photo"):
        assert await _put(api, uid, step) == 204, step


def _jpeg(size: tuple[int, int] = (600, 900)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (180, 160, 150)).save(buf, "JPEG")
    return buf.getvalue()


async def test_v4_steps_only_for_v4_client_and_unfinished_entry(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79990740001")
    got = await _get(api, uid)
    assert (got["required"], got["flow"], got["step"]) == (True, 4, "styles")
    # Клиент без `flow=4` (старый JS до OTA) шагов v4 не знает — вход для него закрыт.
    for flow in (None, 3):
        old = await _get(api, uid, flow)
        assert (old["required"], old["step"]) == (False, "done")
    # Посреди входа 3 или колоды — v4 со стилей, чужой ответ Нити не наследуется.
    mid3 = await _user(
        sm,
        "+79990740002",
        onboarding_state={"flow": 3, "step": "collage", "answer_id": 77, "build_id": 5},
    )
    got = await _get(api, mid3)
    assert (got["flow"], got["step"], got["answer_id"], got["build_id"]) == (
        4,
        "styles",
        None,
        None,
    )
    deck = await _user(sm, "+79990740003", onboarding_state={"step": "photo", "deck_done": True})
    assert (await _get(api, deck))["step"] == "styles"
    # Пройденный вход не открывается заново.
    done = await _user(sm, "+79990740004", onboarding_version=3)
    assert (await _get(api, done))["required"] is False


async def test_questionnaire_goes_forward_and_back_and_survives_a_kill(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    uid = await _user(sm, "+79990740005")
    await _get(api, uid)
    # Дальше стилей — только когда отвечены все 28.
    r = await api.put("/onboarding/state", json={"step": "about"}, headers=_auth(uid))
    assert (r.status_code, r.json()["error"]) == (409, "styles_incomplete")
    await _answers(api, uid)
    assert await _put(api, uid, "about") == 204
    assert await _put(api, uid, "styles") == 204  # назад
    assert await _put(api, uid, "about") == 204
    assert await _put(api, uid, "limits") == 204
    assert await _put(api, uid, "boards") == 409  # мимо фото нельзя
    assert await _put(api, uid, "photo") == 204
    # Приложение убили на фото — вернётся на фото, анкета на месте.
    got = await _get(api, uid)
    assert got["step"] == "photo"
    style = (await api.get("/style/v4", headers=_auth(uid))).json()
    assert style["styles_done"] is True and style["next_style"] is None
    assert await _put(api, uid, "limits") == 204  # назад с фото
    assert await _put(api, uid, "photo") == 204
    async with sm() as s:
        steps = (
            await s.scalars(
                select(AnalyticsEvent.props["step"].astext).where(
                    AnalyticsEvent.event_type == "onboarding_step"
                )
            )
        ).all()
    assert sorted(set(steps)) == ["about", "limits", "photo", "styles"]
    assert queues == {"answers": [], "builds": []}


async def test_photo_to_boards_starts_the_entry_triple(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    uid = await _user(sm, "+79990740006")
    await _to_photo(api, uid)
    assert await _put(api, uid, "boards", with_photos=False) == 204
    st = await _state(sm, uid)
    assert st["step"] == "boards" and st["build_error"] is None
    assert queues["builds"] == [st["build_id"]]
    async with sm() as s:
        b = await s.get(MoodBuild, st["build_id"])
    assert b is not None and (b.trigger, b.reason, b.status) == (
        "first",
        mood_consts.NO_PHOTOS,
        "queued",
    )
    got = await _get(api, uid)
    assert (got["step"], got["build_id"], got["build_error"]) == ("boards", b.id, None)
    # Назад от мудбордов нельзя: тройка уже рисуется.
    assert await _put(api, uid, "photo") == 409


async def test_entry_triple_that_cannot_start_says_why(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79990740007")
    await _to_photo(api, uid)
    monkeypatch.setattr(get_settings(), "mood_image_provider", "off")
    assert await _put(api, uid, "boards", with_photos=True) == 204
    got = await _get(api, uid)
    assert (got["step"], got["build_id"], got["build_error"]) == (
        "boards",
        None,
        "mood_unavailable",
    )
    assert queues["builds"] == []
    # Дальше — Нить по анкете, без мудбордов.
    assert await _put(api, uid, "nit") == 204
    st = await _state(sm, uid)
    assert queues["answers"] == [st["answer_id"]]


async def test_queue_down_fails_the_build_and_entry_goes_on(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    async def _down(_build_id: int) -> None:
        raise ConnectionError("valkey down")

    app.dependency_overrides[get_mood_build_enqueuer] = lambda: _down
    uid = await _user(sm, "+79990740008")
    await _to_photo(api, uid)
    assert await _put(api, uid, "boards") == 204
    st = await _state(sm, uid)
    async with sm() as s:
        b = await s.get(MoodBuild, st["build_id"])
    assert b is not None and (b.status, b.error) == ("failed", "enqueue")


async def _build(sm: SM, uid: int, **kw: Any) -> int:
    async with sm() as s, s.begin():
        b = MoodBuild(user_id=uid, req_id=str(uuid.uuid4()), trigger="first", status="done", **kw)
        s.add(b)
        await s.flush()
        return b.id


async def _at_boards(api: httpx.AsyncClient, sm: SM, phone: str) -> int:
    uid = await _user(sm, phone)
    await _to_photo(api, uid)
    assert await _put(api, uid, "boards", with_photos=False) == 204
    return uid


async def test_ready_triple_asks_nit_once_and_again_only_on_boards(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    uid = await _at_boards(api, sm, "+79990740009")
    s = get_settings()
    first_build = await _build(sm, uid)
    first = await onboarding3.on_collage_ready(sm, s, uid, first_build)
    assert first is not None
    assert await onboarding3.on_collage_ready(sm, s, uid, first_build) is None
    second_build = await _build(sm, uid)
    second = await onboarding3.on_collage_ready(sm, s, uid, second_build)
    assert second is not None and second != first
    st = await _state(sm, uid)
    assert (st["answer_id"], st["build_id"]) == (second, second_build)
    assert await _put(api, uid, "nit") == 204
    assert await onboarding3.on_collage_ready(sm, s, uid, await _build(sm, uid)) is None
    # Не во входе — ничего.
    other = await _user(sm, "+79990740010")
    assert await onboarding3.on_collage_ready(sm, s, other, first_build) is None


async def test_to_nit_before_the_triple_asks_from_answers(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    uid = await _at_boards(api, sm, "+79990740011")
    assert await _put(api, uid, "nit") == 204  # «Дальше, мудборды пришлю» на 90-й секунде
    st = await _state(sm, uid)
    assert queues["answers"] == [st["answer_id"]] and st["want_look"] is True
    async with sm() as s:
        q = await s.scalar(
            select(StylistMessage).where(
                StylistMessage.user_id == uid, StylistMessage.author_kind == "user"
            )
        )
    # Тройка ещё рисуется — вопрос без неё (опора — анкета).
    assert q is not None and (q.payload or {})["context"] == {
        "kind": "collage",
        "id": 0,
        "label": "По твоему мудборду",
    }


async def test_without_nit_entry_gets_catalog_looks(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.stylist import thread

    monkeypatch.setattr(thread, "available", lambda _s: False)
    uid = await _at_boards(api, sm, "+79990740012")
    assert (
        await onboarding3.on_collage_ready(sm, get_settings(), uid, await _build(sm, uid)) is None
    )
    st = await _state(sm, uid)
    async with sm() as s:
        answer = await s.get(StylistMessage, st["answer_id"])
    assert answer is not None and answer.status == "done"
    assert (answer.payload or {})["fallback"] == "catalog"


async def test_first_look_once_per_entry_by_phone_grant(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[dict[str, Any]] = []

    async def fake_start(*_a: Any, **kw: Any) -> list[int]:
        started.append(kw)
        return []

    monkeypatch.setattr(on_me, "start", fake_start)

    async def _ready_user(phone: str) -> int:
        uid = await _user(sm, phone)
        async with sm() as s, s.begin():
            q = StylistMessage(user_id=uid, author_kind="user", kind="text", status="done")
            s.add(q)
            await s.flush()
            a = StylistMessage(user_id=uid, author_kind="nit", kind="look", status="done")
            s.add(a)
            await s.flush()
            user = await s.get(User, uid)
            assert user is not None
            await onboarding2_service.merge_state(
                s, user, {"flow": 4, "step": "nit", "want_look": True, "answer_id": a.id}
            )
        return uid

    s = get_settings()
    redis_stub: Any = FakeRedis(decode_responses=True)
    uid = await _ready_user("+79990740013")
    storage = MemoryStorageProvider()
    assert await onboarding3.start_first_look(sm, redis_stub, storage, s, _noop, uid) == "started"
    assert started and started[0]["entry"] is True and started[0]["n"] == 0
    assert await onboarding3.start_first_look(sm, redis_stub, storage, s, _noop, uid) is None
    # Тот же номер на новом аккаунте: грант входа уже потрачен.
    async with sm() as session, session.begin():
        await free_grants.claim(session, s, phone="+79990740014", kind="onboarding")
    other = await _ready_user("+79990740014")
    assert (
        await onboarding3.start_first_look(sm, redis_stub, storage, s, _noop, other) == "grant_used"
    )
    assert len(started) == 1


async def test_old_entry_routes_are_closed_in_v4(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]]
) -> None:
    uid = await _user(sm, "+79990740015", tryon_model_key="tryon-model/me.jpg")
    await _get(api, uid)
    # Первый образ ставит сервер после ответа Нити (security 17.11, M-1); отметок входа 3 нет.
    assert (await api.post("/onboarding/tryon", headers=_auth(uid))).status_code == 409
    r = await api.post(
        "/onboarding/photo-marks", json={"tryon": True, "face": True}, headers=_auth(uid)
    )
    assert r.status_code in (404, 405)


async def test_photo_slots_need_consent_and_replace_cleanly(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    def put(uid: int, slot: str) -> Any:
        return api.post(
            f"/style/v4/photos/{slot}",
            files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
            headers=_auth(uid),
        )

    no = await _user(sm, "+79990740016")
    r = await put(no, "face1")
    assert (r.status_code, r.json()["error"]) == (403, "consent_required")

    uid = await _user(sm, "+79990740017", mood_face_consent=True)
    assert (await put(uid, "selfie")).status_code == 404
    first = await put(uid, "face1")
    assert first.status_code == 200, first.text
    url1 = first.json()["photos"]["face1"]
    key1 = url1.removeprefix("memory://")
    assert key1.startswith(f"mood4/{uid}/face1-") and key1 in mem_storage.store
    second = (await put(uid, "face1")).json()["photos"]["face1"]
    assert second != url1 and key1 not in mem_storage.store  # замена — прежний объект удалён
    await put(uid, "body")
    gone = await api.delete("/style/v4/photos/face1", headers=_auth(uid))
    assert gone.status_code == 200 and set(gone.json()["photos"]) == {"body"}
    assert second.removeprefix("memory://") not in mem_storage.store
    async with sm() as s:
        row = await s.get(StyleProfile, uid)
    assert row is not None and set(row.mood_photos or {}) == {"body"}


async def test_good_body_photo_becomes_the_tryon_photo(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    queues: dict[str, list[int]],
) -> None:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        uid = await _user(sm, "+79990740018", mood_face_consent=True)
        await _to_photo(api, uid)
        r = await api.post(
            "/style/v4/photos/body",
            files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
            headers=_auth(uid),
        )
        assert r.status_code == 200, r.text
        assert await _put(api, uid, "boards", with_photos=True) == 204
        build_id = queues["builds"][0]
        await mood_worker.run_mood_build(
            _ctx(sm, redis, mem_storage, Recording()),
            build_id,  # type: ignore[arg-type]
        )
        async with sm() as s:
            user = await s.get(User, uid)
            row = await s.get(StyleProfile, uid)
        assert user is not None and (user.tryon_model_key or "").startswith("tryon-model/")
        assert row is not None and row.mood_photos is not None
        first_model = user.tryon_model_key
        assert row.mood_photos[mood_worker.BODY_USED] == row.mood_photos["body"]

        # Фото, которое модель не признала, в примерку не идёт; то же фото второй раз — тоже.
        async with sm() as s, s.begin():
            b = MoodBuild(user_id=uid, req_id="again-1", trigger="rebuild", status="queued")
            s.add(b)
            await s.flush()
            again = b.id
        await mood_worker.run_mood_build(
            _ctx(sm, redis, mem_storage, Recording()),
            again,  # type: ignore[arg-type]
        )
        async with sm() as s:
            user = await s.get(User, uid)
        assert user is not None and user.tryon_model_key == first_model
        await redis.delete("mood:delete_requests")
    finally:
        await redis.aclose()


async def test_rejected_body_photo_stays_out_of_tryon(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    queues: dict[str, list[int]],
) -> None:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        uid = await _user(sm, "+79990740019", mood_face_consent=True)
        await _to_photo(api, uid)
        await api.post(
            "/style/v4/photos/body",
            files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
            headers=_auth(uid),
        )
        assert await _put(api, uid, "boards", with_photos=True) == 204
        await mood_worker.run_mood_build(
            _ctx(sm, redis, mem_storage, Recording(verdicts={"body": "minor"})),  # type: ignore[arg-type]
            queues["builds"][0],
        )
        async with sm() as s:
            user = await s.get(User, uid)
        assert user is not None and not (user.tryon_model_key or "").startswith("tryon-model/")
        await redis.delete("mood:delete_requests")
    finally:
        await redis.aclose()


# ── Шаг 8: аналитика входа ─────────────────────────────────────────────────────────────────


async def _steps(sm: SM, uid: int) -> list[dict[str, Any]]:
    async with sm() as s:
        rows = await s.scalars(
            select(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "onboarding_step")
            .order_by(AnalyticsEvent.id)
        )
        return [dict(r.props or {}) for r in rows if (r.props or {}).get("step")]


async def test_entry_steps_carry_counts_and_back(
    api: httpx.AsyncClient, sm: SM, queues: dict[str, list[int]], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79990740081", mood_face_consent=True)
    await _get(api, uid)
    await _answers(api, uid)
    assert await _put(api, uid, "about") == 204
    assert await _put(api, uid, "styles") == 204  # назад
    for step in ("about", "limits", "photo"):
        assert await _put(api, uid, step) == 204
    up = await api.post(
        "/style/v4/photos/body",
        files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
        headers=_auth(uid),
    )
    assert up.status_code == 200
    assert await _put(api, uid, "boards", with_photos=True) == 204

    got = await _steps(sm, uid)
    styles = [e for e in got if e["step"] == "styles" and e["outcome"] == "done"]
    assert styles and styles[0]["r_yes"] == list(P01["r"].values()).count("yes")
    assert sum(styles[0][f"r_{k}"] for k in ("yes", "try", "mood", "part", "no")) == 28
    assert {"step": "about", "outcome": "back"}.items() <= next(
        e for e in got if e["outcome"] == "back"
    ).items()
    photo = next(e for e in got if e["step"] == "photo")
    assert photo["outcome"] == "photos" and photo["refs"] == 1


async def test_crm_funnel_counts_entry_by_people_and_bridge_by_items(sm: SM) -> None:
    from app.api.admin_analytics import funnels
    from app.services import analytics

    async with sm() as s, s.begin():
        for step, outcome in (("styles", "done"), ("styles", "done"), ("photo", "no_photos")):
            analytics.emit(s, "onboarding_step", props={"step": step, "outcome": outcome})
        analytics.emit(s, "onboarding_step", props={"step": "about", "outcome": "back"})
        for level in ("saved", "taste", "taste", "none"):
            analytics.emit(s, "mood_bridge", props={"level": level, "found": level != "none"})
    async with sm() as s:
        out = await funnels(None, s, 14)  # type: ignore[arg-type]
    by = {st.key: st.count for st in out.entry_v4}
    assert by["styles"] >= 2 and by["photo"] >= 1 and by["about"] == 0
    assert by["photo_with"] == 0
    br = {st.key: st.count for st in out.bridge}
    assert br["taste"] >= 2 and br["saved"] >= 1 and br["none"] >= 1


def test_entry_screens_are_known_to_analytics() -> None:
    from app.services import analytics

    for part in ("Start", "Styles", "About", "Limits", "Photo", "Boards", "Nit"):
        assert f"Onb4{part}" in analytics.CLIENT_SCREENS
    assert {"Onboarding2", "MoodPhotos"} <= analytics.CLIENT_SCREENS


# ── Гейты 20.11: фото в рост → примерка только из тройки входа и после проверки фото тела ──────


class _Checker:
    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.calls = 0

    async def check(self, *, image: bytes, mime: str, face: bool = False) -> Any:
        from app.services.body_photo_check import BodyCheck

        self.calls += 1
        return BodyCheck(ok=self.ok, reasons=() if self.ok else ("child",))


async def _entry_with_body(
    api: httpx.AsyncClient, sm: SM, phone: str, queues: dict[str, list[int]]
) -> tuple[int, int]:
    uid = await _user(sm, phone, mood_face_consent=True)
    await _to_photo(api, uid)
    r = await api.post(
        "/style/v4/photos/body",
        files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    assert await _put(api, uid, "boards", with_photos=True) == 204
    return uid, queues["builds"][-1]


async def test_body_photo_failing_the_body_check_stays_out_of_tryon(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    queues: dict[str, list[int]],
) -> None:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        uid, build_id = await _entry_with_body(api, sm, "+79990740091", queues)
        checker = _Checker(ok=False)
        ctx = {**_ctx(sm, redis, mem_storage, Recording()), "body_checker": checker}
        await mood_worker.run_mood_build(ctx, build_id)
        async with sm() as s:
            user = await s.get(User, uid)
            build = await s.get(MoodBuild, build_id)
        assert checker.calls == 1
        assert build is not None and build.status == "done"  # мудборды есть, примерки на фото нет
        assert user is not None and not (user.tryon_model_key or "").startswith("tryon-model/")
        await redis.delete("mood:delete_requests")
    finally:
        await redis.aclose()


async def test_body_photo_from_a_later_triple_does_not_replace_tryon_photo(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    queues: dict[str, list[int]],
) -> None:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        uid, first = await _entry_with_body(api, sm, "+79990740092", queues)
        # Тройка входа — с фото, не прошедшим проверку: примерки на фото нет.
        entry_ctx = {
            **_ctx(sm, redis, mem_storage, Recording()),
            "body_checker": _Checker(ok=False),
        }
        await mood_worker.run_mood_build(entry_ctx, first)
        async with sm() as s, s.begin():
            b = MoodBuild(user_id=uid, req_id="later-1", trigger="try", status="queued")
            s.add(b)
            await s.flush()
            later = b.id
        checker = _Checker(ok=True)
        ctx = {**_ctx(sm, redis, mem_storage, Recording()), "body_checker": checker}
        await mood_worker.run_mood_build(ctx, later)
        async with sm() as s:
            user = await s.get(User, uid)
        assert checker.calls == 0
        assert user is not None and not (user.tryon_model_key or "").startswith("tryon-model/")
        await redis.delete("mood:delete_requests")
    finally:
        await redis.aclose()


async def test_orphan_mood4_photos_are_swept(sm: SM, mem_storage: MemoryStorageProvider) -> None:
    from datetime import timedelta

    uid = await _user(sm, "+79990740093")
    kept, orphan, fresh = (
        f"mood4/{uid}/body-a.jpg",
        f"mood4/{uid}/face1-old.jpg",
        f"mood4/{uid}/x.jpg",
    )
    for k in (kept, orphan, fresh):
        await mem_storage.put(k, b"x", "image/jpeg")
    old = datetime.now(UTC) - timedelta(hours=3)
    mem_storage.put_at[kept] = old
    mem_storage.put_at[orphan] = old
    async with sm() as s, s.begin():
        s.add(StyleProfile(user_id=uid, mood_photos={"body": kept}))
    n = await mood_worker.sweep_mood4_orphans({"sm": sm, "storage": mem_storage})
    assert n == 1
    assert (
        kept in mem_storage.store and fresh in mem_storage.store and orphan not in mem_storage.store
    )
