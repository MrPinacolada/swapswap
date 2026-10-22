"""Волна 4, шаг 4 (`18-wave4-spec.md`): фото в вопросе — загрузка, одноразовый слот, разбор кадра
(ребёнок — отказ и удаление, не одежда — готовый текст), вещь с фото — якорь `p1`, свип
неотправленных."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select

from app.api.deps import get_stylist_answer_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.new_accent import StylistMessage
from app.models.user import User
from app.services.storage import MemoryStorageProvider
from app.services.stylist import texts, thread
from app.services.weather import StubWeatherProvider
from app.workers import stylist as worker
from tests.test_stylist_answer import ROUTE_OK, SM, WRITE_OK, FakeProvider, _catalog

SWEATER = {
    "group": "TOPS",
    "category_word": "Свитер",
    "color": "GREY",
    "material": "KNIT",
    "warmth": "WARM",
}
SEEN_OK = {
    "items": [SWEATER],
    "person_present": True,
    "child_present": False,
    "not_clothing": False,
}


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", True)
    monkeypatch.setattr(s, "shop_feed_enabled", True)


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


@pytest.fixture
def queued(api: httpx.AsyncClient) -> list[int]:
    got: list[int] = []

    async def _enqueue(answer_id: int) -> None:
        got.append(answer_id)

    app.dependency_overrides[get_stylist_answer_enqueuer] = lambda: _enqueue
    return got


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (120, 120, 120)).save(buf, "JPEG")
    return buf.getvalue()


async def _user(sm: SM, phone: str, *, consent: bool = True) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", trans_border_consent=consent)
        s.add(u)
        await s.flush()
        return u.id


async def _upload(api: httpx.AsyncClient, uid: int) -> httpx.Response:
    return await api.post(
        "/stylist/photo",
        files={"photo": ("p.jpg", _jpeg(), "image/jpeg")},
        headers=_auth(uid),
    )


async def _send(api: httpx.AsyncClient, uid: int, photo_id: str) -> httpx.Response:
    return await api.post(
        "/stylist/messages",
        json={"client_msg_id": uuid.uuid4().hex, "text": "С чем носить?", "photo_id": photo_id},
        headers=_auth(uid),
    )


async def _run(
    sm: SM, redis: Any, storage: MemoryStorageProvider, answer_id: int, prov: Any
) -> StylistMessage:
    ctx = {
        "sm": sm,
        "app_redis": redis,
        "storage": storage,
        "stylist_provider": prov,
        "weather_provider": StubWeatherProvider(),
    }
    await worker.run_stylist_answer(ctx, answer_id)
    async with sm() as s:
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        return row


async def _question(sm: SM, answer: StylistMessage) -> StylistMessage:
    async with sm() as s:
        q = await s.get(StylistMessage, int((answer.payload or {})["reply_to"]))
        assert q is not None
        return q


async def test_upload_is_private_one_shot_and_needs_consent(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, queued: list[int]
) -> None:
    uid = await _user(sm, "+79990430001")
    r = await _upload(api, uid)
    assert r.status_code == 201, r.text
    photo_id = r.json()["photo_id"]
    keys = [k for k in mem_storage.store if k.startswith(f"stylist/{uid}/")]
    assert len(keys) == 1

    sent = await _send(api, uid, photo_id)
    assert sent.status_code == 202, sent.text
    q = await _question(sm, StylistMessage(payload={"reply_to": sent.json()["question"]["id"]}))
    assert (q.payload or {})["photo_key"] == keys[0]
    # Слот одноразовый: второй вопрос с тем же фото — «прикрепи ещё раз».
    async with sm() as s, s.begin():
        a = await s.get(StylistMessage, sent.json()["answer"]["id"])
        assert a is not None
        a.status = "done"
    again = await _send(api, uid, photo_id)
    assert again.status_code == 422 and again.json()["error"] == "stylist_photo_expired"

    no = await _user(sm, "+79990430002", consent=False)
    assert (await _upload(api, no)).status_code == 403


async def test_upload_has_own_daily_cap(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "stylist_photo_per_day", 2)
    uid = await _user(sm, "+79990430003")
    assert (await _upload(api, uid)).status_code == 201
    assert (await _upload(api, uid)).status_code == 201
    assert (await _upload(api, uid)).status_code == 429


async def test_photo_item_is_anchor_p1_and_photo_goes_only_to_its_call(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Any,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990430004")
    photo_id = (await _upload(api, uid)).json()["photo_id"]
    answer_id = (await _send(api, uid, photo_id)).json()["answer"]["id"]
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK, read_photo=SEEN_OK)
    row = await _run(sm, redis, mem_storage, answer_id, prov)
    assert row.status == "done" and row.kind == "look", row.text
    looks = (row.payload or {})["looks"]
    assert looks and all(
        any(m["role"] == "photo" and m["word"] == "свитер" for m in look["members"])
        for look in looks
    )
    assert not (row.text or "").startswith(texts.SAVED_PREFIX)  # вещь с фото — её
    chips = (row.payload or {})["chips"]
    assert chips[0] == "add_photo_item" and chips[-1] == "own_only" and len(chips) <= 3

    tools = [b["tools"][0]["name"] for b in prov.bodies]
    assert tools[0] == "read_photo"
    images = [
        i
        for i, b in enumerate(prov.bodies)
        for m in b["messages"]
        for block in m["content"]
        if block.get("type") == "image"
    ]
    assert images == [0]  # фото — только в разбор кадра
    later = "".join(
        str(block.get("text") or "")
        for b in prov.bodies[1:]
        for m in b["messages"]
        for block in m["content"]
    )
    assert "на фото: свитер · серый · трикотаж · тёплое" in later
    assert "p1 свитер (с фото вопроса)" in later


async def test_child_in_frame_refuses_and_deletes_photo(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Any,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79990430005")
    photo_id = (await _upload(api, uid)).json()["photo_id"]
    answer_id = (await _send(api, uid, photo_id)).json()["answer"]["id"]
    child = {**SEEN_OK, "items": [], "child_present": True}
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK, read_photo=child)
    row = await _run(sm, redis, mem_storage, answer_id, prov)
    assert row.kind == "system" and row.text == texts.PHOTO_CHILD
    assert len(prov.bodies) == 1  # ни разбора вопроса, ни ответа
    q = await _question(sm, row)
    assert "photo_key" not in (q.payload or {}) and (q.payload or {})["photo_gone"] is True
    assert not [k for k in mem_storage.store if k.startswith(f"stylist/{uid}/")]


async def test_not_clothing_answers_with_template(
    api: httpx.AsyncClient,
    sm: SM,
    redis: Any,
    mem_storage: MemoryStorageProvider,
    queued: list[int],
) -> None:
    uid = await _user(sm, "+79990430006")
    photo_id = (await _upload(api, uid)).json()["photo_id"]
    answer_id = (await _send(api, uid, photo_id)).json()["answer"]["id"]
    # Надпись на кадре в слове вещи не проходит: слово — кириллицей, иначе слово группы.
    junk = {**SEEN_OK, "items": [], "not_clothing": True}
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK, read_photo=junk)
    row = await _run(sm, redis, mem_storage, answer_id, prov)
    assert row.text == texts.PHOTO_NOTHING and (row.payload or {})["chips"] == ["shoot_item"]


async def test_sweep_deletes_only_unsent_photos(
    sm: SM, redis: Any, mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79990430007")
    await mem_storage.put(f"stylist/{uid}/sent.jpg", b"x", "image/jpeg")
    await mem_storage.put(f"stylist/{uid}/lost.jpg", b"x", "image/jpeg")
    async with sm() as s, s.begin():
        s.add(
            StylistMessage(
                user_id=uid,
                author_kind="user",
                kind="text",
                text="?",
                status="done",
                payload={"photo_key": f"stylist/{uid}/sent.jpg"},
            )
        )
    await redis.delete(thread.PENDING_PHOTOS)  # ключ вне `rl:*`: тесты до этого его наполняли
    past = datetime.now(UTC).timestamp() - 1
    await redis.zadd(
        thread.PENDING_PHOTOS, {f"stylist/{uid}/sent.jpg": past, f"stylist/{uid}/lost.jpg": past}
    )
    ctx = {"sm": sm, "app_redis": redis, "storage": mem_storage}
    assert await worker.sweep_stylist_photo_orphans(ctx) == 1
    assert f"stylist/{uid}/sent.jpg" in mem_storage.store
    assert f"stylist/{uid}/lost.jpg" not in mem_storage.store
    assert await redis.zcard(thread.PENDING_PHOTOS) == 0
    async with sm() as s:
        assert (await s.scalars(select(StylistMessage))).first() is not None
