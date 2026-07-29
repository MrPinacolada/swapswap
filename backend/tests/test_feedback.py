"""D-72 «Написать нам»: create (auth / validation / per-day quota) + CRM triage (list default-open
+ kind filter + moderator guard + forward-only status) + retention purge. ACs from the BA-gate."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import FeedbackKind, FeedbackStatus
from app.models.feedback import Feedback
from app.models.user import User
from app.workers.retention import purge_feedback


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, moderator: bool = False
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


async def test_create_happy_path_trims_and_defaults_new(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330001")
    r = await api.post(
        "/feedback",
        json={
            "kind": "BUG",
            "text": "  Кнопка не работает  ",
            "app_version": "0.1.0",
            "platform": "IOS",
        },
        headers=_auth(uid),
    )
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None
        assert fb.kind is FeedbackKind.BUG and fb.status is FeedbackStatus.NEW
        assert fb.text == "Кнопка не работает"  # trimmed (AC-2 guard: whitespace stripped)
        assert fb.platform is not None and fb.platform.value == "IOS"
        assert fb.app_version == "0.1.0" and fb.user_id == uid


async def test_create_requires_auth(api: httpx.AsyncClient) -> None:
    assert (await api.post("/feedback", json={"kind": "WISH", "text": "hi"})).status_code == 401


async def test_create_blank_text_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330002")
    r = await api.post("/feedback", json={"kind": "OTHER", "text": "   "}, headers=_auth(uid))
    assert r.status_code == 422


async def test_create_too_long_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330003")
    r = await api.post("/feedback", json={"kind": "BUG", "text": "x" * 2001}, headers=_auth(uid))
    assert r.status_code == 422


async def test_create_quota_429(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feedback_max_per_day", 2)
    uid = await _user(sm, "+79993330004")
    for _ in range(2):
        ok = await api.post("/feedback", json={"kind": "WISH", "text": "идея"}, headers=_auth(uid))
        assert ok.status_code == 201
    r = await api.post("/feedback", json={"kind": "WISH", "text": "ещё"}, headers=_auth(uid))
    assert r.status_code == 429 and r.json()["error"] == "feedback_quota_exceeded"


async def test_admin_list_default_open_and_kind_filter(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993330005")
    mod = await _user(sm, "+79993330006", moderator=True)
    await api.post("/feedback", json={"kind": "BUG", "text": "баг"}, headers=_auth(author))
    await api.post("/feedback", json={"kind": "WISH", "text": "хочу"}, headers=_auth(author))
    r = await api.get("/admin/feedback", headers=_auth(mod))  # no status → open queue (NEW+SEEN)
    assert r.status_code == 200 and len(r.json()) == 2
    r2 = await api.get("/admin/feedback?kind=BUG", headers=_auth(mod))
    assert len(r2.json()) == 1 and r2.json()[0]["kind"] == "BUG"
    assert r2.json()[0]["user_name"] == "Аня"


async def test_admin_list_non_moderator_403(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330007")
    assert (await api.get("/admin/feedback", headers=_auth(uid))).status_code == 403


async def test_status_forward_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993330008")
    mod = await _user(sm, "+79993330009", moderator=True)
    fid = (
        await api.post("/feedback", json={"kind": "BUG", "text": "баг"}, headers=_auth(author))
    ).json()["id"]
    assert (
        await api.post(f"/admin/feedback/{fid}/status", json={"status": "SEEN"}, headers=_auth(mod))
    ).status_code == 204
    assert (
        await api.post(f"/admin/feedback/{fid}/status", json={"status": "DONE"}, headers=_auth(mod))
    ).status_code == 204
    back = await api.post(
        f"/admin/feedback/{fid}/status", json={"status": "SEEN"}, headers=_auth(mod)
    )
    assert back.status_code == 409  # forward-only: DONE is terminal
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.status is FeedbackStatus.DONE
        assert fb.resolved_at is not None and fb.seen_at is not None


async def test_done_hidden_from_open_queue(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993330010")
    mod = await _user(sm, "+79993330011", moderator=True)
    fid = (
        await api.post("/feedback", json={"kind": "OTHER", "text": "тест"}, headers=_auth(author))
    ).json()["id"]
    await api.post(f"/admin/feedback/{fid}/status", json={"status": "DONE"}, headers=_auth(mod))
    assert len((await api.get("/admin/feedback", headers=_auth(mod))).json()) == 0
    assert len((await api.get("/admin/feedback?status=DONE", headers=_auth(mod))).json()) == 1


async def test_purge_feedback_only_old_done(sm: async_sessionmaker[AsyncSession]) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        u = User(phone="+79993330012", name="Аня")
        s.add(u)
        await s.flush()
        s.add_all(
            [
                Feedback(
                    user_id=u.id,
                    kind=FeedbackKind.BUG,
                    text="old",
                    status=FeedbackStatus.DONE,
                    resolved_at=now - timedelta(days=200),
                ),
                Feedback(
                    user_id=u.id,
                    kind=FeedbackKind.WISH,
                    text="recent",
                    status=FeedbackStatus.DONE,
                    resolved_at=now - timedelta(days=10),
                ),
                Feedback(
                    user_id=u.id, kind=FeedbackKind.OTHER, text="open", status=FeedbackStatus.NEW
                ),
            ]
        )
    purged = await purge_feedback(sm, days=180)
    assert purged == 1
    async with sm() as s:
        remaining = (await s.execute(select(Feedback))).scalars().all()
        assert len(remaining) == 2  # recent DONE + open NEW survive
