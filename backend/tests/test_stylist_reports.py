"""Волна 4, шаг 5 (`18-wave4-spec.md`): жалоба на ответ Нити и очередь CRM «Жалобы → Нить»."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import stylist as stylist_api
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.enums import AdminAuditAction
from app.models.new_accent import StylistMessage, StylistReport
from app.models.user import User
from app.services import account_service
from app.services.storage import MemoryStorageProvider
from app.services.stylist import reports

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)


@pytest.fixture
def ops_sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    got: list[dict[str, Any]] = []

    async def _send(*_a: object, **kw: Any) -> int:
        got.append(kw)
        return 1

    monkeypatch.setattr(stylist_api.ops_notify, "send", _send)
    return got


async def _user(sm: SM, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", trans_border_consent=True, is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


async def _pair(sm: SM, uid: int, *, status: str = "done") -> int:
    """Вопрос и готовый ответ с образом — как после воркера."""
    async with sm() as s, s.begin():
        q = StylistMessage(
            user_id=uid,
            author_kind="user",
            kind="text",
            text="Что надеть на выставку?",
            client_msg_id=uuid.uuid4().hex,
            status="done",
        )
        s.add(q)
        await s.flush()
        a = StylistMessage(
            user_id=uid,
            author_kind="nit",
            kind="look",
            text="Серый жакет и прямые брюки.",
            status=status,
            payload={
                "reply_to": q.id,
                "model": "claude-sonnet-5",
                "prompt_v": "nit-1",
                "looks": [
                    {
                        "members": [
                            {"word": "жакет", "role": "own", "wid": 7},
                            {"word": "брюки", "role": "shop", "pid": 9},
                        ]
                    }
                ],
                "shop_line": {"text": "Брюки из магазина"},
            },
        )
        s.add(a)
        await s.flush()
        return a.id


async def _report(
    api: httpx.AsyncClient, uid: int, answer_id: int, **body: object
) -> httpx.Response:
    return await api.post(
        f"/stylist/messages/{answer_id}/report",
        json={"reason": "wrong", **body},
        headers=_auth(uid),
    )


async def test_report_is_a_snapshot_and_idempotent(
    api: httpx.AsyncClient, sm: SM, accent_on: None, ops_sent: list[dict[str, Any]]
) -> None:
    uid = await _user(sm, "+79990410001")
    aid = await _pair(sm, uid)
    r = await _report(api, uid, aid, comment="  не тот повод  ")
    assert r.status_code == 204, r.text
    again = await _report(api, uid, aid, reason="other")
    assert again.status_code == 204
    async with sm() as s:
        rows = (await s.scalars(select(StylistReport))).all()
    assert len(rows) == 1
    row = rows[0]
    assert (row.reason, row.comment, row.status) == ("wrong", "не тот повод", "new")
    assert row.question_text == "Что надеть на выставку?"
    assert row.answer_text == "Серый жакет и прямые брюки."
    assert (row.model, row.prompt_v) == ("claude-sonnet-5", "nit-1")
    # Образы словами — без id вещей и товаров.
    assert row.answer_looks == [
        {"members": [{"word": "жакет", "role": "own"}, {"word": "брюки", "role": "shop"}]},
        {"shop_line": "Брюки из магазина"},
    ]
    assert ops_sent == []  # не «про тело» — служебный бот молчит


async def test_body_health_pings_ops_once(
    api: httpx.AsyncClient, sm: SM, accent_on: None, ops_sent: list[dict[str, Any]]
) -> None:
    uid = await _user(sm, "+79990410002")
    aid = await _pair(sm, uid)
    assert (await _report(api, uid, aid, reason="body_health")).status_code == 204
    assert (await _report(api, uid, aid, reason="body_health")).status_code == 204
    assert len(ops_sent) == 1
    assert ops_sent[0]["event"] == stylist_api.ops_notify.OpsEvent.STYLIST_REPORT
    # В бот — только номер жалобы, без текста переписки.
    assert set(ops_sent[0]["payload"]) == {"report_id"}


async def test_only_own_done_answers(
    api: httpx.AsyncClient, sm: SM, accent_on: None, ops_sent: list[dict[str, Any]]
) -> None:
    uid = await _user(sm, "+79990410003")
    other = await _user(sm, "+79990410004")
    aid = await _pair(sm, uid)
    queued = await _pair(sm, uid, status="queued")
    assert (await _report(api, other, aid)).status_code == 404
    assert (await _report(api, uid, queued)).status_code == 404
    bad = await _report(api, uid, aid, reason="spam")
    assert bad.status_code == 422


async def test_ten_reports_a_day(
    api: httpx.AsyncClient, sm: SM, accent_on: None, ops_sent: list[dict[str, Any]]
) -> None:
    uid = await _user(sm, "+79990410005")
    answers = [await _pair(sm, uid) for _ in range(reports.PER_DAY + 1)]
    for aid in answers[: reports.PER_DAY]:
        assert (await _report(api, uid, aid)).status_code == 204
    assert (await _report(api, uid, answers[-1])).status_code == 429
    # Повтор уже поданной жалобы потолок не трогает.
    assert (await _report(api, uid, answers[0])).status_code == 204


async def test_snapshot_survives_clear_and_account_deletion(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    ops_sent: list[dict[str, Any]],
    mem_storage: MemoryStorageProvider,
) -> None:
    uid = await _user(sm, "+79990410006")
    aid = await _pair(sm, uid)
    assert (await _report(api, uid, aid)).status_code == 204
    assert (await api.delete("/stylist/thread", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(StylistMessage)) == 0
        row = await s.scalar(select(StylistReport))
    assert row is not None and row.user_id == uid and row.answer_text

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    async with sm() as s:
        row = await s.scalar(select(StylistReport))
    assert row is not None and row.user_id is None and row.answer_text


async def test_crm_queue_and_resolve_are_audited(
    api: httpx.AsyncClient, sm: SM, accent_on: None, ops_sent: list[dict[str, Any]]
) -> None:
    uid = await _user(sm, "+79990410007")
    mod = await _user(sm, "+79990410008", moderator=True)
    first, second = await _pair(sm, uid), await _pair(sm, uid)
    await _report(api, uid, first)
    await _report(api, uid, second, reason="offensive")

    assert (await api.get("/admin/stylist-reports", headers=_auth(uid))).status_code == 403
    r = await api.get("/admin/stylist-reports", headers=_auth(mod))
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 2
    assert [i["reason"] for i in page["items"]] == ["wrong", "offensive"]  # старые сверху
    report_id = page["items"][0]["id"]

    r = await api.post(
        f"/admin/stylist-reports/{report_id}/resolve",
        json={"status": "actioned", "note": "поправили проверку"},
        headers=_auth(mod),
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["status"], done["note"], done["reviewed_by"]) == (
        "actioned",
        "поправили проверку",
        mod,
    )
    left = (await api.get("/admin/stylist-reports", headers=_auth(mod))).json()
    assert left["total"] == 1
    actioned = (await api.get("/admin/stylist-reports?status=actioned", headers=_auth(mod))).json()
    assert [i["id"] for i in actioned["items"]] == [report_id]
    assert (
        await api.post(
            "/admin/stylist-reports/999999/resolve", json={"status": "reviewed"}, headers=_auth(mod)
        )
    ).status_code == 404

    async with sm() as s:
        logs = (await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id))).all()
    actions = [log.action for log in logs]
    assert actions.count(AdminAuditAction.STYLIST_REPORT_VIEW) == 3
    resolved = [log for log in logs if log.action == AdminAuditAction.STYLIST_REPORT_RESOLVED]
    assert len(resolved) == 1
    assert (resolved[0].target_type, resolved[0].target_id, resolved[0].reason) == (
        "stylist_report",
        report_id,
        "actioned",
    )
    # В журнале — ни слова из переписки.
    assert all("жакет" not in (log.reason or "") for log in logs)
