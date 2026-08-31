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
from app.models.admin_audit_log import AdminAuditLog
from app.models.enums import AdminAuditAction, FeedbackKind, FeedbackStatus
from app.models.feedback import Feedback
from app.models.feedback_reply import FeedbackReply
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


# ---- Ответы команды (D-128) -----------------------------------------------------------------


async def _feedback(
    api: httpx.AsyncClient, uid: int, *, kind: str = "BUG", text: str = "баг"
) -> int:
    r = await api.post("/feedback", json={"kind": kind, "text": text}, headers=_auth(uid))
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


async def _reply(api: httpx.AsyncClient, mod: int, fid: int, text: str) -> httpx.Response:
    return await api.post(f"/admin/feedback/{fid}/reply", json={"text": text}, headers=_auth(mod))


async def test_reply_on_new_moves_to_seen_and_stamps_seen_at(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: ответ И ЕСТЬ просмотр — второго клика по «отметить просмотренным» не требуем."""
    author = await _user(sm, "+79993331001")
    mod = await _user(sm, "+79993331002", moderator=True)
    fid = await _feedback(api, author)
    r = await _reply(api, mod, fid, "Починили, спасибо!")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "SEEN" and body["feedback_id"] == fid
    assert body["author_id"] == mod and body["author_name"] == "Аня"
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.status is FeedbackStatus.SEEN and fb.seen_at is not None


async def test_reply_does_not_move_seen_or_done(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: ответ на SEEN/DONE статус НЕ трогает — forward-only не нарушаем, ответ на закрытое
    обращение разрешён (D-128)."""
    author = await _user(sm, "+79993331003")
    mod = await _user(sm, "+79993331004", moderator=True)
    seen_id = await _feedback(api, author)
    await api.post(f"/admin/feedback/{seen_id}/status", json={"status": "SEEN"}, headers=_auth(mod))
    assert (await _reply(api, mod, seen_id, "уточните шаги")).json()["status"] == "SEEN"

    done_id = await _feedback(api, author, kind="WISH", text="хочу")
    await api.post(f"/admin/feedback/{done_id}/status", json={"status": "DONE"}, headers=_auth(mod))
    r = await _reply(api, mod, done_id, "сделали")
    assert r.status_code == 201 and r.json()["status"] == "DONE"
    async with sm() as s:
        fb = await s.get(Feedback, done_id)
        assert fb is not None and fb.status is FeedbackStatus.DONE
        assert fb.resolved_at is not None  # якорь ретеншна ответом НЕ сдвигается


async def test_two_replies_both_land_in_order(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993331005")
    mod = await _user(sm, "+79993331006", moderator=True)
    fid = await _feedback(api, author)
    first = (await _reply(api, mod, fid, "первое")).json()["id"]
    second = (await _reply(api, mod, fid, "второе")).json()["id"]
    assert second > first
    rows = (await api.get("/feedback", headers=_auth(author))).json()
    assert [x["text"] for x in rows[0]["replies"]] == ["первое", "второе"]


async def test_reply_blank_text_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993331007")
    mod = await _user(sm, "+79993331008", moderator=True)
    fid = await _feedback(api, author)
    assert (await _reply(api, mod, fid, "   ")).status_code == 422
    assert (await _reply(api, mod, fid, "")).status_code == 422
    assert (await _reply(api, mod, fid, "x" * 2001)).status_code == 422


async def test_reply_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    author = await _user(sm, "+79993331009")
    fid = await _feedback(api, author)
    assert (await _reply(api, author, fid, "сам себе")).status_code == 403


async def test_reply_unknown_feedback_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79993331010", moderator=True)
    assert (await _reply(api, mod, 987_654, "нет такого")).status_code == 404


async def test_user_list_hides_moderator_identity(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC (контрактный): в пользовательской схеме реплики НЕТ ключей автора — ни в одном сценарии.
    Отвечает «команда SWAP», а не конкретный человек (D-128)."""
    author = await _user(sm, "+79993331011")
    mod = await _user(sm, "+79993331012", moderator=True)
    fid = await _feedback(api, author)
    await _reply(api, mod, fid, "ответ команды")
    rows = (await api.get("/feedback", headers=_auth(author))).json()
    assert len(rows) == 1
    reply = rows[0]["replies"][0]
    assert set(reply) == {"id", "text", "created_at"}
    assert "author_id" not in reply and "author_name" not in reply
    # и на верхнем уровне обращения автора тоже нет
    assert "author_id" not in rows[0] and "author_name" not in rows[0]


async def test_user_list_newest_first_and_only_mine(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mine = await _user(sm, "+79993331013")
    other = await _user(sm, "+79993331014")
    first = await _feedback(api, mine, text="раз")
    second = await _feedback(api, mine, text="два")
    await _feedback(api, other, text="чужое")
    rows = (await api.get("/feedback", headers=_auth(mine))).json()
    assert [x["id"] for x in rows] == [second, first]  # ORDER BY id DESC
    assert all(x["text"] != "чужое" for x in rows)


async def test_user_list_requires_auth(api: httpx.AsyncClient) -> None:
    assert (await api.get("/feedback")).status_code == 401


async def test_has_unread_reply_clears_after_read_on_every_device(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: курсор СЕРВЕРНЫЙ — «прочитал на телефоне» гасит точку и на втором устройстве."""
    author = await _user(sm, "+79993331015")
    mod = await _user(sm, "+79993331016", moderator=True)
    fid = await _feedback(api, author)

    async def unread() -> bool:
        rows = (await api.get("/feedback", headers=_auth(author))).json()
        return bool(rows[0]["has_unread_reply"])

    assert await unread() is False
    await _reply(api, mod, fid, "ответили")
    assert await unread() is True

    # «устройство A» отмечает прочитанным
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204
    # «устройство B» — свежий запрос без всякого локального состояния
    device_b = (await api.get("/feedback", headers=_auth(author))).json()[0]
    assert device_b["has_unread_reply"] is False
    assert len(device_b["replies"]) == 1  # сами ответы никуда не делись

    # новый ответ снова зажигает точку
    await _reply(api, mod, fid, "и ещё")
    assert await unread() is True


async def test_read_is_idempotent_and_monotonic(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: повтор `/read` — no-op, не 500; курсор не откатывается назад (GREATEST)."""
    author = await _user(sm, "+79993331017")
    mod = await _user(sm, "+79993331018", moderator=True)
    fid = await _feedback(api, author)
    # /read по обращению вообще без ответов — валиден (курсор остаётся 0)
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204
    await _reply(api, mod, fid, "раз")
    await _reply(api, mod, fid, "два")
    last = (await _reply(api, mod, fid, "три")).json()["id"]
    for _ in range(3):
        assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.user_read_up_to == last
    # реплики удалены/не добавлены — знак всё равно не поехал назад
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.user_read_up_to == last


async def test_read_foreign_or_missing_is_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: чужое обращение → 404, а не 403 — перебором id не выяснить, что существует."""
    author = await _user(sm, "+79993331019")
    stranger = await _user(sm, "+79993331020")
    fid = await _feedback(api, author)
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(stranger))).status_code == 404
    assert (await api.post("/feedback/987654/read", headers=_auth(author))).status_code == 404


async def test_quota_blocks_sending_but_not_reading(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC: дневная квота висит ТОЛЬКО на отправке. Упершийся в лимит человек обязан дочитать
    ответ — иначе наказание за флуд превращается в блокировку входящей почты."""
    monkeypatch.setattr(get_settings(), "feedback_max_per_day", 1)
    author = await _user(sm, "+79993331021")
    mod = await _user(sm, "+79993331022", moderator=True)
    fid = await _feedback(api, author)
    await _reply(api, mod, fid, "ответ")
    over = await api.post("/feedback", json={"kind": "BUG", "text": "ещё"}, headers=_auth(author))
    assert over.status_code == 429  # окно исчерпано
    assert (await api.get("/feedback", headers=_auth(author))).status_code == 200
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204


async def test_admin_list_carries_replies_author_and_user_deleted(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: в CRM автор виден (аудит), а мягко удалённый аккаунт помечен — модератор должен
    знать, что писать некому (вход человеку закрыт, ответ он не прочитает никогда)."""
    author = await _user(sm, "+79993331023")
    mod = await _user(sm, "+79993331024", moderator=True)
    fid = await _feedback(api, author)
    await _reply(api, mod, fid, "разбираемся")
    rows = (await api.get("/admin/feedback", headers=_auth(mod))).json()
    row = next(x for x in rows if x["id"] == fid)
    assert row["user_deleted"] is False
    assert row["replies"][0]["author_id"] == mod and row["replies"][0]["author_name"] == "Аня"

    async with sm() as s, s.begin():
        u = await s.get(User, author)
        assert u is not None
        u.deleted_at = datetime.now(UTC)
    rows2 = (await api.get("/admin/feedback", headers=_auth(mod))).json()
    assert next(x for x in rows2 if x["id"] == fid)["user_deleted"] is True


async def test_admin_list_survives_null_author(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: удалённый модератор (author_id → SET NULL) не роняет карточку — автор рисуется «—»."""
    author = await _user(sm, "+79993331025")
    mod = await _user(sm, "+79993331026", moderator=True)
    fid = await _feedback(api, author)
    rid = (await _reply(api, mod, fid, "осиротевший ответ")).json()["id"]
    async with sm() as s, s.begin():
        reply = await s.get(FeedbackReply, rid)
        assert reply is not None
        reply.author_id = None
    r = await api.get("/admin/feedback", headers=_auth(mod))
    assert r.status_code == 200, r.text
    row = next(x for x in r.json() if x["id"] == fid)
    assert row["replies"][0]["author_id"] is None and row["replies"][0]["author_name"] == "—"


async def test_purge_feedback_takes_replies_with_it(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """AC: плановая чистка не оставляет сирот — ON DELETE CASCADE на feedback_id.

    Без каскада ответы пережили бы своё обращение и остались свободным текстом модератора про
    человека, которого в журнале уже нет.
    """
    author = await _user(sm, "+79993331027")
    mod = await _user(sm, "+79993331028", moderator=True)
    old_id = await _feedback(api, author, text="старое")
    fresh_id = await _feedback(api, author, kind="WISH", text="свежее")
    await _reply(api, mod, old_id, "ответ на старое")
    await _reply(api, mod, old_id, "второй ответ на старое")
    await _reply(api, mod, fresh_id, "ответ на свежее")
    for fid in (old_id, fresh_id):
        await api.post(f"/admin/feedback/{fid}/status", json={"status": "DONE"}, headers=_auth(mod))
    async with sm() as s, s.begin():
        stale = await s.get(Feedback, old_id)
        assert stale is not None
        stale.resolved_at = datetime.now(UTC) - timedelta(days=200)

    assert await purge_feedback(sm, days=180) == 1
    async with sm() as s:
        assert (await s.get(Feedback, old_id)) is None
        assert (await s.get(Feedback, fresh_id)) is not None
        left = (await s.execute(select(FeedbackReply))).scalars().all()
        assert [r.feedback_id for r in left] == [fresh_id]  # ни одной сироты


# ── журнал модератора + мелочи гейт-прогона 2026-08-30 ────────────────────────────────────────


async def test_reply_is_written_to_the_admin_audit_log(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """D-113: ответ автору обращения — необратимое действие модератора, и журнала у него не было.

    Строку в БД удалить можно, доставленное человеку сообщение — нет. Единственным следом было
    авторство `FeedbackReply.author_id`, а оно обнуляется (`ondelete="SET NULL"`) при удалении
    учётки модератора — то есть исчезает ровно в том случае, ради которого журнал заводился.
    """
    author = await _user(sm, "+79993331051")
    mod = await _user(sm, "+79993331052", moderator=True)
    fid = await _feedback(api, author)

    assert (await _reply(api, mod, fid, "разбираемся")).status_code == 201

    async with sm() as s:
        rows = (await s.scalars(select(AdminAuditLog))).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.action is AdminAuditAction.FEEDBACK_REPLIED
    assert row.moderator_id == mod
    assert row.target_type == "feedback" and row.target_id == fid
    assert row.moderator_ip  # IP — то единственное, что различает операторов при общем пароле
    # Текст ответа в журнал НЕ копируется: он живёт в `feedback_replies` со своим окном (180
    # дней), а журнал — три года; копия молча удлинила бы хранение.
    assert row.reason is None
    # Второй ответ — вторая строка (журнал идёт за фактом, не за обращением).
    assert (await _reply(api, mod, fid, "готово")).status_code == 201
    async with sm() as s:
        assert len((await s.scalars(select(AdminAuditLog))).all()) == 2


async def test_failed_reply_leaves_no_audit_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Инвариант `audit_service`: строка едет ТЕМ ЖЕ коммитом, что действие. Ответ на
    несуществующее обращение — 404 и ни одной записи, иначе журналу нельзя верить."""
    mod = await _user(sm, "+79993331053", moderator=True)
    assert (await _reply(api, mod, 987_654, "нет такого")).status_code == 404
    async with sm() as s:
        assert (await s.scalars(select(AdminAuditLog))).all() == []


async def test_read_cursor_update_is_scoped_by_owner(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Владение проверялось на ОБЪЕКТЕ, а UPDATE шёл по одному `id`. Сейчас это лишь избыточно,
    но любой рефакторинг, убирающий ранний `get`, молча сделал бы из этого кросс-тенантную
    запись — поэтому `user_id` теперь и в WHERE. Чужой курсор не двигается ни при каком исходе.
    """
    author = await _user(sm, "+79993331054")
    stranger = await _user(sm, "+79993331055")
    mod = await _user(sm, "+79993331056", moderator=True)
    fid = await _feedback(api, author)
    await _reply(api, mod, fid, "ответ")

    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(stranger))).status_code == 404
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.user_read_up_to == 0  # курсор владельца не тронут
    assert (await api.post(f"/feedback/{fid}/read", headers=_auth(author))).status_code == 204
    async with sm() as s:
        fb = await s.get(Feedback, fid)
        assert fb is not None and fb.user_read_up_to > 0


async def test_huge_page_is_422_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """`page` без верхней границы давал OFFSET за пределами bigint → asyncpg падал, и ошибка
    ввода приезжала человеку как поломка сервера (и как шум в алертах)."""
    author = await _user(sm, "+79993331057")
    await _feedback(api, author)
    assert (await api.get("/feedback?page=1000000000000", headers=_auth(author))).status_code == 422
    assert (await api.get("/feedback?page=0", headers=_auth(author))).status_code == 422
    assert (await api.get("/feedback?page=1", headers=_auth(author))).status_code == 200
