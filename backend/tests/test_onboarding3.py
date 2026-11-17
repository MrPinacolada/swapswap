"""Вход через мудборд на сервере (SPEC-3, шаги 13–14).

Держит: новые шаги — только клиенту `flow=3` и только на свежем входе, сборке без обновления вход
закрыт; переходы клиента по таблице версии 3 с событием шага; коллаж готов — Нить спрашивает
сама и один раз; «к Нити» без коллажа — вопрос без коллажа; первый образ — один раз за вход, по
гранту номера, на её фото только с отметкой 1; отметки «Твоё фото» пишут раздельные согласия.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_stylist_answer_enqueuer, get_tryon_saved_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.analytics_event import AnalyticsEvent
from app.models.new_accent import MoodBuild, StylistMessage
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import consent_gate, free_grants, onboarding2_service, onboarding3, tryon_model
from app.services.storage import MemoryStorageProvider
from app.services.stylist import on_me

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def answers(api: httpx.AsyncClient) -> list[int]:
    calls: list[int] = []

    async def _enqueue(answer_id: int) -> None:
        calls.append(answer_id)

    app.dependency_overrides[get_stylist_answer_enqueuer] = lambda: _enqueue
    app.dependency_overrides[get_tryon_saved_enqueuer] = lambda: _noop
    return calls


async def _noop(*_a: Any) -> None:
    return None


@pytest.fixture(autouse=True)
def _salt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "phone_hash_salt", "salt-onboarding3")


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


async def test_new_steps_only_for_new_client_and_fresh_entry(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79990730001")
    got = (await api.get("/onboarding/state?flow=3", headers=_auth(uid))).json()
    assert (got["flow"], got["step"]) == (3, "mood")
    # Сборка без входа 3 этих шагов не знает: вход для неё закрыт, а не сломан.
    old = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert (old["required"], old["step"]) == (False, "done")
    # Начатый прежний вход остаётся прежним.
    started = await _user(sm, "+79990730002", onboarding_state={"step": "photo", "deck_done": True})
    keep = (await api.get("/onboarding/state?flow=3", headers=_auth(started))).json()
    assert (keep["flow"], keep["step"]) == (2, "photo")


async def test_client_steps_follow_the_v3_table_with_step_events(
    api: httpx.AsyncClient, sm: SM, answers: list[int]
) -> None:
    uid = await _user(sm, "+79990730003")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    put = lambda step: api.put("/onboarding/state", json={"step": step}, headers=_auth(uid))  # noqa: E731
    assert (await put("photo")).status_code == 204
    assert (await put("nit")).status_code == 409  # фото не решено
    assert (await put("collage")).status_code == 204
    async with sm() as s:
        steps = (
            await s.scalars(
                select(AnalyticsEvent.props["step"].astext).where(
                    AnalyticsEvent.event_type == "onboarding_step"
                )
            )
        ).all()
    assert sorted(steps) == ["mood", "photo"]
    assert answers == []


async def test_collage_ready_asks_nit_once(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990730004")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    for step in ("photo", "collage"):
        await api.put("/onboarding/state", json={"step": step}, headers=_auth(uid))
    async with sm() as s, s.begin():
        b = MoodBuild(user_id=uid, req_id=str(uuid.uuid4()), trigger="first", status="done")
        s.add(b)
        await s.flush()
        bid = b.id
    s = get_settings()
    first = await onboarding3.on_collage_ready(sm, s, uid, bid)
    assert first is not None
    assert await onboarding3.on_collage_ready(sm, s, uid, bid) is None
    st = await _state(sm, uid)
    assert (st["answer_id"], st["build_id"]) == (first, bid)
    # Не во входе — ничего.
    other = await _user(sm, "+79990730005")
    assert await onboarding3.on_collage_ready(sm, s, other, bid) is None


async def test_to_nit_without_collage_asks_from_answers(
    api: httpx.AsyncClient, sm: SM, answers: list[int]
) -> None:
    uid = await _user(sm, "+79990730006")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    for step in ("photo", "collage", "nit"):
        r = await api.put("/onboarding/state", json={"step": step}, headers=_auth(uid))
        assert r.status_code == 204, r.text
    st = await _state(sm, uid)
    assert answers == [st["answer_id"]] and st["want_look"] is True
    async with sm() as s:
        q = await s.scalar(
            select(StylistMessage).where(
                StylistMessage.user_id == uid, StylistMessage.author_kind == "user"
            )
        )
    assert q is not None and (q.payload or {})["context"] == {
        "kind": "collage",
        "id": 0,
        "label": "По твоему мудборду",
    }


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
                s,
                user,
                {"flow": 3, "step": "nit", "want_look": True, "answer_id": a.id},
            )
        return uid

    s = get_settings()
    redis_stub: Any = FakeRedis(decode_responses=True)
    uid = await _ready_user("+79990730007")
    assert (
        await onboarding3.start_first_look(sm, redis_stub, MemoryStorageProvider(), s, _noop, uid)
        == "started"
    )
    assert started and started[0]["entry"] is True and started[0]["n"] == 0
    assert (
        await onboarding3.start_first_look(sm, redis_stub, MemoryStorageProvider(), s, _noop, uid)
        is None
    )
    # Тот же номер на новом аккаунте: грант входа уже потрачен.
    async with sm() as session, session.begin():
        await free_grants.claim(session, s, phone="+79990730008", kind="onboarding")
    other = await _ready_user("+79990730008")
    assert (
        await onboarding3.start_first_look(sm, redis_stub, MemoryStorageProvider(), s, _noop, other)
        == "grant_used"
    )
    assert len(started) == 1


async def test_photo_marks_are_separate_consents(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990730009", tryon_model_key="tryon-model/me.jpg")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        # Вход 3 без отметки 1: своё фото только для лица, примерка — на готовой фигуре.
        assert tryon_model.resolve(user, get_settings()) is None
    r = await api.post(
        "/onboarding/photo-marks", json={"tryon": True, "face": False}, headers=_auth(uid)
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.tryon_consent is True
        assert user.mood_face_consent is not True
        src = tryon_model.resolve(user, get_settings())
        assert src is not None and src.key == "tryon-model/me.jpg"
        rows = await s.scalar(
            select(func.count()).where(UserConsent.user_id == uid, UserConsent.tryon.is_(True))
        )
    assert rows == 1
    figure = await _user(sm, "+79990730010")
    no_photo = await api.post(
        "/onboarding/photo-marks", json={"tryon": False, "face": True}, headers=_auth(figure)
    )
    assert no_photo.status_code == 409


async def test_skipped_questions_still_build_in_entry_only(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    entry = await _user(sm, "+79990730011")
    await api.get("/onboarding/state?flow=3", headers=_auth(entry))
    assert (await api.post("/style/complete", headers=_auth(entry))).status_code == 200
    outside = await _user(sm, "+79990730012", onboarding_version=3)
    assert (await api.post("/style/complete", headers=_auth(outside))).status_code == 409


async def test_marks_need_own_photo_and_bare_photo_is_dropped(
    api: httpx.AsyncClient, sm: SM
) -> None:
    # Отметка примерки без фото — 409, и ничего не записано (проверка до записи).
    bare = await _user(sm, "+79990730013")
    await api.get("/onboarding/state?flow=3", headers=_auth(bare))
    r = await api.post(
        "/onboarding/photo-marks", json={"tryon": True, "face": False}, headers=_auth(bare)
    )
    assert r.status_code == 409
    async with sm() as s:
        user = await s.get(User, bare)
        assert user is not None and not user.tryon_consent
    # Своё фото с двумя пустыми отметками ни для чего не нужно — удаляется.
    own = await _user(sm, "+79990730014", tryon_model_key="tryon-model/me.jpg")
    await api.get("/onboarding/state?flow=3", headers=_auth(own))
    r = await api.post(
        "/onboarding/photo-marks", json={"tryon": False, "face": False}, headers=_auth(own)
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        user = await s.get(User, own)
        assert user is not None
        assert not (user.tryon_model_key or "").startswith("tryon-model/")


async def test_unticked_mark_revokes_and_old_route_is_closed(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79990730015", tryon_model_key="tryon-model/me.jpg")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))

    async def marks(tryon: bool, face: bool) -> int:
        r = await api.post(
            "/onboarding/photo-marks", json={"tryon": tryon, "face": face}, headers=_auth(uid)
        )
        return r.status_code

    assert await marks(True, False) == 204
    # Старая примерка входа во входе 3 закрыта: первый образ ставит сервер (M-1).
    assert (await api.post("/onboarding/tryon", headers=_auth(uid))).status_code == 409
    # Повторный показ экрана, отметку сняла — согласие отозвано, строка журнала (M-2).
    assert await marks(False, False) == 204
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.tryon_consent is False
        assert not consent_gate.foreign_allowed(user, "tryon_body", body_key="tryon-model/x.jpg")
        last = await s.scalar(
            select(UserConsent.tryon)
            .where(UserConsent.user_id == uid)
            .order_by(UserConsent.id.desc())
            .limit(1)
        )
    assert last is False
    # Вне входа 3 ручки отметок нет (L-6).
    old = await _user(sm, "+79990730016", tryon_model_key="tryon-model/old.jpg")
    r = await api.post(
        "/onboarding/photo-marks", json={"tryon": False, "face": False}, headers=_auth(old)
    )
    assert r.status_code == 409


async def _at_collage(api: httpx.AsyncClient, sm: SM, phone: str) -> int:
    uid = await _user(sm, phone)
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    for step in ("photo", "collage"):
        await api.put("/onboarding/state", json={"step": step}, headers=_auth(uid))
    return uid


async def _build(sm: SM, uid: int, **kw: Any) -> int:
    async with sm() as s, s.begin():
        b = MoodBuild(user_id=uid, req_id=str(uuid.uuid4()), trigger="first", status="done", **kw)
        s.add(b)
        await s.flush()
        return b.id


async def test_redo_reasks_nit_only_while_on_collage(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _at_collage(api, sm, "+79990730017")
    s = get_settings()
    first = await onboarding3.on_collage_ready(sm, s, uid, await _build(sm, uid))
    second_build = await _build(sm, uid)
    second = await onboarding3.on_collage_ready(sm, s, uid, second_build)
    assert second is not None and second != first  # «Не то» — Нить по новому коллажу
    st = await _state(sm, uid)
    assert (st["answer_id"], st["build_id"]) == (second, second_build)
    await api.put("/onboarding/state", json={"step": "nit"}, headers=_auth(uid))
    assert await onboarding3.on_collage_ready(sm, s, uid, await _build(sm, uid)) is None


async def test_without_nit_entry_gets_catalog_looks(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.stylist import thread

    monkeypatch.setattr(thread, "available", lambda _s: False)
    uid = await _at_collage(api, sm, "+79990730018")
    assert (
        await onboarding3.on_collage_ready(sm, get_settings(), uid, await _build(sm, uid)) is None
    )
    st = await _state(sm, uid)
    async with sm() as s:
        answer = await s.get(StylistMessage, st["answer_id"])
    assert answer is not None and answer.status == "done"
    assert (answer.payload or {})["fallback"] == "catalog"


async def test_profile_revoke_erases_face_reads_and_toggle_tells_truth(
    api: httpx.AsyncClient, sm: SM
) -> None:
    from app.services import consents

    uid = await _user(
        sm, "+79990730019", mood_face_consent=True, tryon_model_key="tryon-model/me.jpg"
    )
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    read = {"items": [], "palette": ["BEIGE"]}
    face_b = await _build(sm, uid, face_used=True, collage_read=read)
    plain_b = await _build(sm, uid, face_used=False, collage_read=read)
    # Во входе 3 без отметки примерки переключатель «Примерка на моём фото» выключен.
    got = (await api.get("/users/me/consents", headers=_auth(uid))).json()
    assert got["tryon_photo"] is False
    await consents.set_purpose(sm, user_id=uid, purpose="mood_face", on=False)
    async with sm() as s:
        face_row = await s.get(MoodBuild, face_b)
        plain_row = await s.get(MoodBuild, plain_b)
    assert face_row is not None and face_row.collage_read is None
    assert plain_row is not None and plain_row.collage_read == read


async def test_photo_upload_never_grants_tryon_explicit_route_does(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    import io

    from PIL import Image

    from app.api.deps import get_body_check_provider
    from app.services.body_photo_check import BodyCheck

    class _Ok:
        async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck:
            return BodyCheck(ok=True)

    app.dependency_overrides[get_body_check_provider] = lambda: _Ok()
    uid = await _user(sm, "+79990730020")
    await api.get("/onboarding/state?flow=3", headers=_auth(uid))
    buf = io.BytesIO()
    Image.new("RGB", (60, 90), (180, 170, 170)).save(buf, "JPEG")
    r = await api.post(
        "/wardrobe/model/photo",
        files={"photo": ("me.jpg", buf.getvalue(), "image/jpeg")},
        headers=_auth(uid),
    )
    assert r.status_code == 200, r.text
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.tryon_consent is False
        key = user.tryon_model_key
        assert key and not consent_gate.foreign_allowed(user, "tryon_body", body_key=key)
    got = await api.post("/users/me/tryon-consent", json={"platform": "ios"}, headers=_auth(uid))
    assert got.status_code == 200, got.text
    assert got.json()["tryon_photo"] is True
