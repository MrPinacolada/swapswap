"""SWAP 2.0, волна 1, шаг 4: «Нравится / Не очень» на образе (`08-wave1-spec.md` §4)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.look import Look
from app.models.user import User
from app.services import geo, look_service
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань")
        s.add(u)
        await s.flush()
        return u.id


async def _look(sm: SM, uid: int, kind: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        lk = Look(user_id=uid, kind=kind, **kw)  # type: ignore[arg-type]
        s.add(lk)
        await s.flush()
        return lk.id


def _today() -> object:
    return geo.local_day("Казань", datetime.now(UTC))


async def _react(
    api: httpx.AsyncClient,
    uid: int,
    look_id: int,
    reaction: str | None,
    reasons: tuple[str, ...] = (),
) -> httpx.Response:
    return await api.post(
        f"/wardrobe/looks/{look_id}/reaction",
        headers=_auth(uid),
        json={"reaction": reaction, "reasons": list(reasons)},
    )


async def test_closed_outside_2_0(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    uid = await _user(sm, "+79990100001")
    look_id = await _look(sm, uid, "daily", daily_on=_today())
    assert (await _react(api, uid, look_id, "like")).status_code == 404


async def test_someone_elses_look_is_404(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    owner = await _user(sm, "+79990100002")
    other = await _user(sm, "+79990100003")
    look_id = await _look(sm, owner, "daily", daily_on=_today())
    assert (await _react(api, other, look_id, "like")).status_code == 404


async def test_like_on_daily_saves_a_copy_and_undo_removes_it(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, accent_on: None
) -> None:
    uid = await _user(sm, "+79990100004")
    await mem_storage.put("tryon/day.jpg", b"frame", "image/jpeg")
    look_id = await _look(sm, uid, "daily", daily_on=_today(), tryon_result_key="tryon/day.jpg")
    r = await _react(api, uid, look_id, "like")
    assert r.status_code == 200, r.text
    saved = r.json()["saved_look_id"]
    assert saved and r.json()["reaction"] == "like"
    async with sm() as s:
        copy = await s.get(Look, saved)
        assert copy is not None and copy.kind == "manual" and copy.src_look_id == look_id
        copy_key = copy.tryon_result_key
        assert copy_key and copy_key != "tryon/day.jpg" and copy_key in mem_storage.store
    # Повтор — no-op, вторая копия не появляется.
    again = await _react(api, uid, look_id, "like")
    assert again.json()["saved_look_id"] is None
    undo = await _react(api, uid, look_id, None)
    assert undo.json()["reaction"] is None
    async with sm() as s:
        assert await s.get(Look, saved) is None
    assert copy_key not in mem_storage.store
    assert "tryon/day.jpg" in mem_storage.store  # кадр образа дня не тронут


async def test_removing_the_liked_copy_clears_the_like_on_the_daily_look(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """«Убрать образ» у копии «Нравится» снимает и «Нравится» у образа дня (tester 20.10): иначе
    на «Сегодня» сердце залито, а повторный лайк копию не создаёт."""
    uid = await _user(sm, "+79990100009")
    look_id = await _look(sm, uid, "daily", daily_on=_today())
    saved = (await _react(api, uid, look_id, "like")).json()["saved_look_id"]
    r = await api.delete(f"/wardrobe/looks/{saved}", headers=_auth(uid))
    assert r.status_code in (200, 204), r.text
    async with sm() as s:
        src = await s.get(Look, look_id)
        assert src is not None and (src.reaction, src.reacted_at) == (None, None)
    again = await _react(api, uid, look_id, "like")
    assert again.json()["saved_look_id"] is not None


async def test_meh_reasons_are_per_surface(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990100005")
    daily = await _look(sm, uid, "daily", daily_on=_today())
    onb = await _look(sm, uid, "onboarding")
    ok = await _react(api, uid, daily, "meh", ("too_bold", "not_weather"))
    assert ok.json()["reasons"] == ["not_weather", "too_bold"]
    assert (await _react(api, uid, daily, "meh", ("wrong_combo",))).status_code == 422
    assert (await _react(api, uid, onb, "meh", ("too_bold",))).status_code == 422
    manual = await _look(sm, uid, "manual")
    assert (await _react(api, uid, manual, "like")).status_code == 422


async def test_meh_hides_the_onboarding_look_and_like_brings_it_back(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Образ входа уже в Шкафу: копии нет. «Не очень» прячет его из лукбука, «Нравится» — назад."""
    uid = await _user(sm, "+79990100006")
    onb = await _look(sm, uid, "onboarding")
    r = await _react(api, uid, onb, "meh", ("bad_on_photo",))
    assert r.json()["saved_look_id"] is None
    async with sm() as s:
        assert [lk.id for lk in await look_service.list_looks(s, user_id=uid)] == []
    await _react(api, uid, onb, "like")
    async with sm() as s:
        assert [lk.id for lk in await look_service.list_looks(s, user_id=uid)] == [onb]
        copies = (await s.scalars(select(Look).where(Look.src_look_id == onb))).all()
        assert copies == []
