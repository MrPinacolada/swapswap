"""D-63 (Play UGC): блокировка + жалоба на пользователя.

Enforcement is SYMMETRIC and silent: a block in either direction hides the pair's items
from each other's feed, 404s their public profiles and blocks a new request — but a LIVE
deal + its chat deliberately survive (BA FR-1.3/1.5). Reports feed the CRM queue sorted by
unique reporters per target; BANNED reuses the D-22 temp-ban.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    ItemCondition,
    ItemStatus,
    UserReportResolution,
)
from app.models.item import Item
from app.models.user import User
from app.models.user_block import UserBlock
from app.models.user_report import UserReport


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, name: str | None = None
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=name or phone[-4:], district="Москва", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_TSHIRTS", name="Футболки", base_price_points=6, group_key="TOPS")
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    *,
    status: ItemStatus = ItemStatus.ACTIVE,
    title: str = "Футболка",
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title=title,
            status=status,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Москва",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _agreed_deal(
    sm: async_sessionmaker[AsyncSession], *, giver: int, receiver: int, cid: int
) -> tuple[int, int]:
    """A LIVE (AGREED) deal + its RESERVED item — the state a block must not disturb."""
    async with sm() as s, s.begin():
        item = Item(
            owner_id=giver,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Пальто",
            status=ItemStatus.RESERVED,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Москва",
        )
        s.add(item)
        await s.flush()
        deal = Deal(
            item_id=item.id,
            giver_id=giver,
            receiver_id=receiver,
            status=DealStatus.AGREED,
            accepted_at=datetime.now(UTC),
        )
        s.add(deal)
        await s.flush()
        return deal.id, item.id


async def _feed_ids(api: httpx.AsyncClient, uid: int) -> set[int]:
    r = await api.get("/items/feed", headers=_auth(uid))
    assert r.status_code == 200, r.text
    return {it["id"] for it in r.json()}


async def _report_rows(sm: async_sessionmaker[AsyncSession]) -> list[UserReport]:
    async with sm() as s:
        return list((await s.scalars(select(UserReport).order_by(UserReport.id))).all())


# ── (1) Feed: symmetric exclusion + unblock restores ─────────────────────────────────────────


async def test_block_hides_items_from_feed_both_ways_and_unblock_restores(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79996300001")
    b = await _user(sm, "+79996300002")
    cid = await _category(sm)
    item_a = await _item(sm, a, cid, title="Вещь А")
    item_b = await _item(sm, b, cid, title="Вещь Б")

    assert item_b in await _feed_ids(api, a) and item_a in await _feed_ids(api, b)

    # A blocks B → the pair's items vanish in BOTH directions (silent symmetry).
    assert (await api.post(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    assert item_b not in await _feed_ids(api, a)
    assert item_a not in await _feed_ids(api, b)

    # Unblock → both feeds recover.
    assert (await api.delete(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    assert item_b in await _feed_ids(api, a)
    assert item_a in await _feed_ids(api, b)


# ── (2) Request: 404 anti-enum in both directions ────────────────────────────────────────────


async def test_request_on_blocked_pair_item_404_both_ways(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79996300011")
    b = await _user(sm, "+79996300012")
    cid = await _category(sm)
    item_a = await _item(sm, a, cid)
    item_b = await _item(sm, b, cid)

    assert (await api.post(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    # B requests the blocker's item → same 404 as a nonexistent item (no «ты заблокирован» leak).
    r = await api.post(f"/items/{item_a}/request", headers=_auth(b))
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    # And the blocker can't grab the blocked user's item either (symmetry).
    r = await api.post(f"/items/{item_b}/request", headers=_auth(a))
    assert r.status_code == 404 and r.json()["error"] == "not_found"


# ── (3) Public profiles: 404 symmetric ───────────────────────────────────────────────────────


async def test_public_profiles_404_symmetric(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79996300021")
    b = await _user(sm, "+79996300022")
    viewer = await _user(sm, "+79996300023")

    assert (await api.post(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    for who, whom in ((a, b), (b, a)):
        assert (await api.get(f"/users/{whom}/public", headers=_auth(who))).status_code == 404
        assert (await api.get(f"/users/{whom}/items", headers=_auth(who))).status_code == 404
    # A third party still sees both profiles — the block is pair-scoped, not a global hide.
    assert (await api.get(f"/users/{a}/public", headers=_auth(viewer))).status_code == 200
    assert (await api.get(f"/users/{b}/public", headers=_auth(viewer))).status_code == 200


# ── (4) LIVE deal + chat survive a block (BA FR-1.3/1.5) ─────────────────────────────────────


async def test_live_deal_chat_and_cancel_survive_block(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+79996300031")
    receiver = await _user(sm, "+79996300032")
    cid = await _category(sm)
    deal_id, _item_id = await _agreed_deal(sm, giver=giver, receiver=receiver, cid=cid)

    assert (await api.post(f"/users/{receiver}/block", headers=_auth(giver))).status_code == 204

    # Chat keeps working for BOTH participants — no auto-cancel, no frozen meetup.
    r = await api.post(
        f"/deals/{deal_id}/chat",
        json={"text": "Встречаемся как договорились?"},
        headers=_auth(receiver),
    )
    assert r.status_code == 201, r.text
    r = await api.post(
        f"/deals/{deal_id}/chat", json={"text": "Да, в 19:00 у метро."}, headers=_auth(giver)
    )
    assert r.status_code == 201, r.text

    # And the normal cancel path stays available (block ≠ deal mutation).
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(receiver))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"


# ── (5) Idempotency + validation of block/unblock ────────────────────────────────────────────


async def test_block_unblock_idempotent_and_listed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79996300041")
    b = await _user(sm, "+79996300042", name="Лена")

    for _ in range(2):  # re-block is a silent 204 (ON CONFLICT DO NOTHING)
        assert (await api.post(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    async with sm() as s:
        count = len(list(await s.scalars(select(UserBlock.id))))
    assert count == 1  # no duplicate rows

    listed = await api.get("/users/me/blocked", headers=_auth(a))
    assert listed.status_code == 200
    assert [(e["id"], e["name"]) for e in listed.json()] == [(b, "Лена")]
    # The blocked side's list stays empty — direction is never disclosed.
    assert (await api.get("/users/me/blocked", headers=_auth(b))).json() == []

    for _ in range(2):  # unblock replay (no row) is also 204
        assert (await api.delete(f"/users/{b}/block", headers=_auth(a))).status_code == 204
    assert (await api.get("/users/me/blocked", headers=_auth(a))).json() == []


async def test_block_self_422_and_unknown_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    a = await _user(sm, "+79996300051")
    r = await api.post(f"/users/{a}/block", headers=_auth(a))
    assert r.status_code == 422 and r.json()["error"] == "self_block"
    assert (await api.post("/users/999999/block", headers=_auth(a))).status_code == 404


async def test_block_list_masks_hidden_profiles_and_operators_are_not_targets(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """HR5 2026-10-19 (M-5): «заблокировать по id → прочитать список» не раскрывает имя и аватар
    скрытого профиля (#41), а строку оператора CRM (R-56) заблокировать нельзя вовсе."""
    from app.models.user import admin_phone

    a = await _user(sm, "+79996300061")
    hidden = await _user(sm, "+79996300062", name="Скрытая")
    async with sm() as s, s.begin():
        row = await s.get(User, hidden)
        assert row is not None
        row.public_hidden = True
        row.avatar_url = "avatars/hidden.jpg"
        op = User(
            phone=admin_phone("marina"),
            name="Оператор Марина",
            public_hidden=True,
            is_moderator=True,
        )
        s.add(op)
        await s.flush()
        operator = op.id
    assert (await api.post(f"/users/{hidden}/block", headers=_auth(a))).status_code == 204
    assert (await api.post(f"/users/{operator}/block", headers=_auth(a))).status_code == 404
    listed = (await api.get("/users/me/blocked", headers=_auth(a))).json()
    assert listed == [{"id": hidden, "name": None, "avatar_url": None}]


async def test_block_has_a_per_user_window(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "user_block_per_hour", 2)
    a = await _user(sm, "+79996300071")
    others = [await _user(sm, f"+7999630007{i}") for i in range(2, 5)]
    codes = [(await api.post(f"/users/{o}/block", headers=_auth(a))).status_code for o in others]
    assert codes == [204, 204, 429]


# ── (6) Report: happy / dedup / note_required / self ─────────────────────────────────────────


async def test_report_happy_path_writes_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    reporter = await _user(sm, "+79996300061")
    target = await _user(sm, "+79996300062")
    r = await api.post(
        f"/users/{target}/report",
        json={"reason": "SCAM_NO_SHOW", "note": "Не пришла на встречу дважды"},
        headers=_auth(reporter),
    )
    assert r.status_code == 204, r.text
    rows = await _report_rows(sm)
    assert len(rows) == 1
    row = rows[0]
    assert row.reporter_id == reporter and row.reported_user_id == target
    assert row.reason.value == "SCAM_NO_SHOW" and row.note == "Не пришла на встречу дважды"
    assert row.resolved_at is None and row.resolution is None


async def test_report_pair_dedup_24h_silent_204(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    reporter = await _user(sm, "+79996300071")
    target = await _user(sm, "+79996300072")
    body = {"reason": "SPAM", "note": None}
    assert (
        await api.post(f"/users/{target}/report", json=body, headers=_auth(reporter))
    ).status_code == 204
    # Same pair inside the 24h window → silent 204, NO second row.
    assert (
        await api.post(f"/users/{target}/report", json=body, headers=_auth(reporter))
    ).status_code == 204
    assert len(await _report_rows(sm)) == 1


async def test_report_other_without_note_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    reporter = await _user(sm, "+79996300081")
    target = await _user(sm, "+79996300082")
    for note in (None, "   "):  # whitespace-only is not a note
        r = await api.post(
            f"/users/{target}/report",
            json={"reason": "OTHER", "note": note},
            headers=_auth(reporter),
        )
        assert r.status_code == 422 and r.json()["error"] == "note_required"
    assert await _report_rows(sm) == []  # and the failed attempts never burned the pair window


async def test_report_self_422_unknown_404_hidden_ok(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    reporter = await _user(sm, "+79996300091")
    r = await api.post(
        f"/users/{reporter}/report", json={"reason": "SPAM"}, headers=_auth(reporter)
    )
    assert r.status_code == 422 and r.json()["error"] == "self_report"
    assert (
        await api.post("/users/999999/report", json={"reason": "SPAM"}, headers=_auth(reporter))
    ).status_code == 404
    # public_hidden target is still reportable — «спрятался ≠ неприкосновенен».
    hidden = await _user(sm, "+79996300092")
    async with sm() as s, s.begin():
        (await s.get(User, hidden)).public_hidden = True  # type: ignore[union-attr]
    assert (
        await api.post(f"/users/{hidden}/report", json={"reason": "SPAM"}, headers=_auth(reporter))
    ).status_code == 204


async def test_report_daily_quota_429(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "report_user_max_per_day", 2)
    reporter = await _user(sm, "+79996300101")
    targets = [await _user(sm, f"+7999630011{i}") for i in range(3)]
    for target in targets[:2]:
        assert (
            await api.post(
                f"/users/{target}/report", json={"reason": "SPAM"}, headers=_auth(reporter)
            )
        ).status_code == 204
    r = await api.post(
        f"/users/{targets[2]}/report", json={"reason": "SPAM"}, headers=_auth(reporter)
    )
    assert r.status_code == 429 and r.json()["error"] == "report_quota_exceeded"
    assert len(await _report_rows(sm)) == 2


# ── (7) Admin queue: sorting, resolve, replay 409, 403 ───────────────────────────────────────


async def test_admin_queue_sorted_by_unique_reporters_then_recency(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79996300201")
    r1 = await _user(sm, "+79996300202")
    r2 = await _user(sm, "+79996300203")
    r3 = await _user(sm, "+79996300204")
    hot = await _user(sm, "+79996300205", name="Хот")  # 2 unique reporters (older reports)
    solo = await _user(sm, "+79996300206", name="Соло")  # 1 reporter (newest report)

    for reporter in (r1, r2):
        assert (
            await api.post(f"/users/{hot}/report", json={"reason": "SPAM"}, headers=_auth(reporter))
        ).status_code == 204
    assert (
        await api.post(f"/users/{solo}/report", json={"reason": "SPAM"}, headers=_auth(r3))
    ).status_code == 204

    r = await api.get("/admin/user-reports", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    # More UNIQUE reporters wins over recency; within a target — newest first.
    assert [row["target"]["id"] for row in body] == [hot, hot, solo]
    assert body[0]["reporter_count"] == 2 and body[2]["reporter_count"] == 1
    assert {body[0]["reporter"]["id"], body[1]["reporter"]["id"]} == {r1, r2}
    assert body[0]["reason"] == "SPAM" and "created_at" in body[0]


async def test_admin_resolve_banned_sets_banned_until_and_replay_409(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79996300211")
    reporter = await _user(sm, "+79996300212")
    target = await _user(sm, "+79996300213")
    assert (
        await api.post(
            f"/users/{target}/report",
            json={"reason": "FAKE_ACCOUNT", "note": "Фотографии из каталога"},
            headers=_auth(reporter),
        )
    ).status_code == 204
    report_id = (await _report_rows(sm))[0].id

    r = await api.post(
        f"/admin/user-reports/{report_id}/resolve",
        json={"resolution": "BANNED"},
        headers=_auth(mod),
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        banned = await s.get(User, target)
        assert banned is not None and banned.banned_until is not None
        assert banned.banned_until > datetime.now(UTC)  # D-22 temp-ban, now + fraud_ban_days
        row = await s.get(UserReport, report_id)
        assert row is not None and row.resolution == UserReportResolution.BANNED
        assert row.resolved_at is not None and row.resolved_by == mod

    # One-shot: replaying an already-resolved report → 409 (no re-judging).
    replay = await api.post(
        f"/admin/user-reports/{report_id}/resolve",
        json={"resolution": "DISMISSED"},
        headers=_auth(mod),
    )
    assert replay.status_code == 409 and replay.json()["error"] == "already_resolved"
    # The queue no longer shows it (open by default)…
    assert (await api.get("/admin/user-reports", headers=_auth(mod))).json() == []
    # …but the resolved tab does.
    resolved = (await api.get("/admin/user-reports?resolved=true", headers=_auth(mod))).json()
    assert [row["id"] for row in resolved] == [report_id]


async def test_admin_user_reports_forbidden_for_non_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79996300221")
    assert (await api.get("/admin/user-reports", headers=_auth(plain))).status_code == 403
    assert (
        await api.post(
            "/admin/user-reports/1/resolve", json={"resolution": "WARNED"}, headers=_auth(plain)
        )
    ).status_code == 403
