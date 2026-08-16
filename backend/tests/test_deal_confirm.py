"""Sprint 5: two-phase confirm (T2/T3), dispute (T7), moderator resolve (T8), deal chat
(D-25), and rating recompute (D-13). Covers the ledger invariants (T2 zero-journal, T3
single CREDIT, cross-path dedup vs a simulated T6), per-transition actor-guards, the
fraud penalty + temp-ban (D-22), chat access scoping, and rating floor/denominator."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.enums import ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services.points_service import (
    apply_ledger_entry,
    atomic,
    get_balance,
    get_balance_detail,
)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker, *, key: str = "DRESSES") -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(sm: async_sessionmaker, owner_id: int, category_id: int, *, price: int = 7) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=price,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker, user_id: int, amount: int) -> None:
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"seed:{user_id}",
        )


async def _request(api: httpx.AsyncClient, item_id: int, user_id: int) -> httpx.Response:
    return await api.post(f"/items/{item_id}/request", headers=_auth(user_id))


async def _accept(api: httpx.AsyncClient, deal_id: int, giver_id: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver_id))


async def _giver_confirm(api: httpx.AsyncClient, deal_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/giver-confirm", headers=_auth(uid))


async def _receiver_confirm(api: httpx.AsyncClient, deal_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/receiver-confirm", headers=_auth(uid))


async def _dispute(api: httpx.AsyncClient, deal_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/dispute", headers=_auth(uid))


async def _resolve(
    api: httpx.AsyncClient, deal_id: int, mod_id: int, outcome: str
) -> httpx.Response:
    return await api.post(
        f"/admin/deals/{deal_id}/resolve?outcome={outcome}", headers=_auth(mod_id)
    )


async def _count(sm: async_sessionmaker, user_id: int, tx_type: PointsTxType) -> int:
    async with sm() as s:
        stmt = select(func.count()).select_from(PT).where(
            PT.user_id == user_id, PT.type == tx_type
        )
        return int(await s.scalar(stmt) or 0)


async def _setup_agreed(
    api: httpx.AsyncClient, sm: async_sessionmaker, base: str, *, price: int = 7, grant: int = 9
) -> tuple[int, int, int, int]:
    """(giver, taker, item, deal_id) in AGREED — request + accept done."""
    giver = await _user(sm, f"{base}1")
    taker = await _user(sm, f"{base}2")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=price)
    await _grant(sm, taker, grant)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _accept(api, deal_id, giver)).status_code == 200
    return giver, taker, item, deal_id


# --- T2 · giver-confirm -----------------------------------------------------------------


async def test_giver_confirm_no_journal(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_0")
    r = await _giver_confirm(api, deal_id, giver)
    assert r.status_code == 200 and r.json()["status"] == "GIVER_CONFIRMED"
    assert r.json()["giver_confirmed_at"] is not None
    # T2 writes NO ledger row — taker still holds exactly one HOLD, giver no CREDIT.
    assert await _count(sm, taker, PointsTxType.HOLD) == 1
    assert await _count(sm, giver, PointsTxType.CREDIT) == 0


async def test_giver_confirm_no_revert_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # No giver-cancel path exists in Sprint 5; re-confirming is a safe no-op (stays confirmed).
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_1")
    assert (await _giver_confirm(api, deal_id, giver)).status_code == 200
    r2 = await _giver_confirm(api, deal_id, giver)
    assert r2.status_code == 200 and r2.json()["status"] == "GIVER_CONFIRMED"


async def test_giver_confirm_not_giver_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_2")
    r = await _giver_confirm(api, deal_id, taker)  # receiver can't giver-confirm
    assert r.status_code == 404


# --- T3 · receiver-confirm --------------------------------------------------------------


async def test_receiver_confirm_before_giver_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_3")
    r = await _receiver_confirm(api, deal_id, taker)  # giver hasn't confirmed yet
    assert r.status_code == 422 and r.json()["error"] == "giver_not_confirmed"


async def test_receiver_confirm_completes_and_credits(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_4", price=7, grant=9)
    await _giver_confirm(api, deal_id, giver)
    r = await _receiver_confirm(api, deal_id, taker)
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    assert r.json()["receiver_confirmed_at"] is not None
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.HANDED_OVER
        assert await get_balance(s, giver) == 7  # CREDIT minted
        # Taker: HOLD is now a permanent burn → available 2, held back to 0 (deal terminal).
        available, held, _committed = await get_balance_detail(s, taker)
        assert (available, held) == (2, 0)


async def test_receiver_confirm_idempotent_single_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_5")
    await _giver_confirm(api, deal_id, giver)
    assert (await _receiver_confirm(api, deal_id, taker)).status_code == 200
    r2 = await _receiver_confirm(api, deal_id, taker)  # replay
    assert r2.status_code == 200 and r2.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1  # exactly one CREDIT


async def test_receiver_confirm_concurrent_single_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_6")
    await _giver_confirm(api, deal_id, giver)
    rs = await asyncio.gather(
        _receiver_confirm(api, deal_id, taker), _receiver_confirm(api, deal_id, taker)
    )
    assert all(r.status_code == 200 for r in rs)
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1  # race → one CREDIT


async def test_receiver_confirm_not_receiver_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_7")
    await _giver_confirm(api, deal_id, giver)
    r = await _receiver_confirm(api, deal_id, giver)  # giver can't receiver-confirm
    assert r.status_code == 404


async def test_completed_ws_payload_role_and_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#13: deal:completed is self-describing PER RECIPIENT — the giver's frame carries
    role='giver' + the +N `credit` (drives «Вещь дома»), the receiver's carries role='receiver'
    and NO credit (a light ack). This is what lets the client stop inferring role/amount from a
    race-prone global balance diff (which misattributed both under concurrent settlements)."""
    from app.ws.manager import manager

    sent: list[tuple[int, dict[str, object]]] = []

    async def _record(user_id: int, payload: dict[str, object]) -> None:
        sent.append((user_id, payload))

    monkeypatch.setattr(manager, "send_to_user", _record)
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_ws1", price=7, grant=9)
    await _giver_confirm(api, deal_id, giver)
    sent.clear()  # capture only the completion fan-out (ignore accept/giver-confirm)
    assert (await _receiver_confirm(api, deal_id, taker)).status_code == 200
    completed = {u: p for (u, p) in sent if p.get("type") == "deal:completed"}
    assert completed[giver]["role"] == "giver" and completed[giver]["credit"] == 7
    assert completed[giver]["deal_id"] == deal_id and completed[giver]["item_id"] == item
    assert completed[taker]["role"] == "receiver" and "credit" not in completed[taker]


async def test_resolve_giver_ws_payload_role_and_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T8 moderator giver-resolve is a settled handover → same enriched deal:completed frame."""
    from app.ws.manager import manager

    sent: list[tuple[int, dict[str, object]]] = []

    async def _record(user_id: int, payload: dict[str, object]) -> None:
        sent.append((user_id, payload))

    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_ws2", price=7)
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_ws2m", moderator=True)
    monkeypatch.setattr(manager, "send_to_user", _record)
    assert (await _resolve(api, deal_id, mod, "giver")).status_code == 200
    completed = {u: p for (u, p) in sent if p.get("type") == "deal:completed"}
    assert completed[giver]["role"] == "giver" and completed[giver]["credit"] == 7
    assert completed[taker]["role"] == "receiver" and "credit" not in completed[taker]


# --- T7 · dispute -----------------------------------------------------------------------


async def test_dispute_from_agreed_freezes(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_8")
    r = await _dispute(api, deal_id, taker)
    assert r.status_code == 200 and r.json()["status"] == "DISPUTED"
    assert r.json()["disputed_at"] is not None
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.RESERVED  # frozen, not released
        assert await _count(sm, giver, PointsTxType.CREDIT) == 0  # no settlement


async def test_dispute_from_giver_confirmed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_9")
    await _giver_confirm(api, deal_id, giver)
    r = await _dispute(api, deal_id, giver)
    assert r.status_code == 200 and r.json()["status"] == "DISPUTED"


async def test_third_party_dispute_404(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_a")
    intruder = await _user(sm, "+792000_a9")
    r = await _dispute(api, deal_id, intruder)
    assert r.status_code == 404


async def test_dispute_from_requested_409(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+792000_b1")
    taker = await _user(sm, "+792000_b2")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]  # REQUESTED, not accepted
    r = await _dispute(api, deal_id, taker)
    assert r.status_code == 409


# --- T8 · moderator resolve -------------------------------------------------------------


async def test_resolve_giver_completes(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_c")
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_c9", moderator=True)
    r = await _resolve(api, deal_id, mod, "giver")
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.HANDED_OVER
        assert await get_balance(s, giver) == 7  # CREDIT minted in giver's favour


async def test_resolve_receiver_refunds_and_penalizes(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_d", price=7, grant=9)
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_d9", moderator=True)
    r = await _resolve(api, deal_id, mod, "receiver")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # back in the feed
        assert await get_balance(s, taker) == 9  # HOLD released → fully refunded
        assert await get_balance(s, giver) == 0  # no CREDIT
        g = await s.get(User, giver)
        assert g is not None
        assert g.rating_penalty == 1.0  # fraud penalty accrued (D-22)
        assert g.banned_until is not None  # temp-ban set
        assert g.rating < 4.0  # 4.0 floor − 1.0 penalty → clamped below floor


async def test_non_moderator_resolve_403(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_e")
    await _dispute(api, deal_id, taker)
    r = await _resolve(api, deal_id, giver, "giver")  # giver is not a moderator
    assert r.status_code == 403


async def test_resolve_idempotent_giver(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_f")
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_f9", moderator=True)
    assert (await _resolve(api, deal_id, mod, "giver")).status_code == 200
    r2 = await _resolve(api, deal_id, mod, "giver")  # replay
    assert r2.status_code == 200 and r2.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1


async def test_resolve_invalid_outcome_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_g")
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_g9", moderator=True)
    r = await _resolve(api, deal_id, mod, "sideways")
    assert r.status_code == 422


async def test_cross_path_credit_dedup(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """A T6 auto-settle (Sprint 6) and a T8 giver-resolve share key=credit:deal:{id}. Simulate
    a committed T6 by pre-inserting that CREDIT row, then resolve-for-giver → no double credit."""
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_h", price=7)
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    # Pre-insert the CREDIT the T6 worker would have written.
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=giver,
            tx_type=PointsTxType.CREDIT,
            amount=7,
            idempotency_key=f"credit:deal:{deal_id}",
            related_deal_id=deal_id,
        )
    mod = await _user(sm, "+792000_h9", moderator=True)
    r = await _resolve(api, deal_id, mod, "giver")
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1  # ON CONFLICT → no second CREDIT
    async with sm() as s:
        assert await get_balance(s, giver) == 7  # credited exactly once


async def test_fraud_ban_blocks_request_403(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_i")
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_i9", moderator=True)
    await _resolve(api, deal_id, mod, "receiver")  # bans the giver (fraud)
    # The banned giver now tries to receive someone else's item → blocked.
    other = await _user(sm, "+792000_i8")
    cid2 = await _category(sm, key="BAGS")  # distinct key — DRESSES already exists in this test
    item2 = await _item(sm, other, cid2)
    await _grant(sm, giver, 9)
    r = await _request(api, item2, giver)
    assert r.status_code == 403 and r.json()["error"] == "account_banned"


# --- D-25 · chat ------------------------------------------------------------------------


async def test_chat_seed_on_accept(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_j")
    async with sm() as s:
        rows = list(await s.scalars(select(ChatMessage).where(ChatMessage.deal_id == deal_id)))
    assert len(rows) == 1
    assert rows[0].sender_id is None and "встрет" in rows[0].text.lower()  # system seed


async def test_chat_send_and_list(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_k")
    r = await api.post(
        f"/deals/{deal_id}/chat", json={"text": "Привет! Когда удобно?"}, headers=_auth(taker)
    )
    assert r.status_code == 201 and r.json()["sender_id"] == taker
    lst = await api.get(f"/deals/{deal_id}/chat", headers=_auth(giver))
    assert lst.status_code == 200
    texts = [m["text"] for m in lst.json()]
    assert "Привет! Когда удобно?" in texts  # newest-first page includes it + the seed


async def test_chat_third_party_read_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_l")
    intruder = await _user(sm, "+792000_l9")
    r = await api.get(f"/deals/{deal_id}/chat", headers=_auth(intruder))
    assert r.status_code == 404


async def test_chat_send_blank_422(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_m")
    r = await api.post(f"/deals/{deal_id}/chat", json={"text": "   "}, headers=_auth(taker))
    assert r.status_code == 422


async def test_chat_write_blocked_after_terminal_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_n")
    await _giver_confirm(api, deal_id, giver)
    await _receiver_confirm(api, deal_id, taker)  # COMPLETED → chat read-only
    r = await api.post(f"/deals/{deal_id}/chat", json={"text": "ещё?"}, headers=_auth(taker))
    assert r.status_code == 422 and r.json()["error"] == "deal_closed"
    # ...but history stays readable in a terminal status (D-25).
    lst = await api.get(f"/deals/{deal_id}/chat", headers=_auth(taker))
    assert lst.status_code == 200 and len(lst.json()) >= 1


# --- D-13 · rating + GET /deals ---------------------------------------------------------


async def test_rating_floor_under_three_deals(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_o")
    await _giver_confirm(api, deal_id, giver)
    await _receiver_confirm(api, deal_id, taker)  # 1 completed deal each (<3 → floor 4.0)
    async with sm() as s:
        g = await s.get(User, giver)
        t = await s.get(User, taker)
        assert g is not None and t is not None
        assert g.rating == 4.0 and t.rating == 4.0


async def test_rating_ratio_at_three_deals(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+792000_p1")
    taker = await _user(sm, "+792000_p2")
    cid = await _category(sm)
    await _grant(sm, taker, 30)
    items = [await _item(sm, giver, cid, price=7) for _ in range(3)]
    # Complete 2 of 3; leave the 3rd in AGREED (still counts toward the denominator).
    for it in items[:2]:
        d = (await _request(api, it, taker)).json()["id"]
        await _accept(api, d, giver)
        await _giver_confirm(api, d, giver)
        await _receiver_confirm(api, d, taker)
    d3 = (await _request(api, items[2], taker)).json()["id"]
    await _accept(api, d3, giver)  # AGREED → accepted_at set → denominator = 3
    async with sm() as s:
        t = await s.get(User, taker)
        assert t is not None
        assert round(t.rating, 2) == 3.33  # 5 × 2/3, denominator = deals reaching AGREED


async def test_partner_profile_carries_declensions(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """D-48: GET /deals/{id}/partner exposes the partner's pre-declined first name so the client
    renders «Написать Ане» / «теперь у Лены». Null when the name can't be declined confidently."""
    from app.services.declension import decline_name

    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_decl")
    async with sm() as s, s.begin():
        g = await s.get(User, giver)
        assert g is not None
        g.name = "Аня"
        g.name_cases = decline_name("Аня")
    r = await api.get(f"/deals/{deal_id}/partner", headers=_auth(taker))
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Аня"
    assert body["name_dative"] == "Ане"
    assert body["name_genitive"] == "Ани"
    assert body["name_instrumental"] == "Аней"


async def test_my_deals_active_filter(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_q")
    # Active list (default) shows the live AGREED deal for both roles.
    r_giver = await api.get("/deals", headers=_auth(giver))
    assert r_giver.status_code == 200
    ids = [d["id"] for d in r_giver.json()]
    assert deal_id in ids
    body = next(d for d in r_giver.json() if d["id"] == deal_id)
    assert body["item_title"] == "Платье" and body["item_photo_url"]
    r_taker = await api.get("/deals", headers=_auth(taker))
    assert deal_id in [d["id"] for d in r_taker.json()]


async def test_resolve_opposite_outcome_after_resolved_409(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """QS-L12 (B-65): once a dispute is resolved, resolving the OPPOSITE outcome must 409
    (deal_not_disputed) — a settled deal can't flip (no double-credit / refund-after-settle)."""
    giver, taker, item, deal_id = await _setup_agreed(api, sm, "+792000_l12")
    await _giver_confirm(api, deal_id, giver)
    await _dispute(api, deal_id, taker)
    mod = await _user(sm, "+792000_l12m", moderator=True)
    assert (await _resolve(api, deal_id, mod, "giver")).status_code == 200  # → COMPLETED
    r = await _resolve(api, deal_id, mod, "receiver")  # opposite outcome on a settled deal
    assert r.status_code == 409 and r.json()["error"] == "deal_not_disputed"


# ─────────────── D-54 (#7): «состояние соответствует фото?» при receiver-confirm ───────────────


async def test_condition_mismatch_penalizes_giver_settlement_unchanged(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """«Хуже, чем на фото» → штраф рейтингу отдающего; CREDIT/сеттлмент НЕ меняется (получателю
    нет денежного рычага — иначе враньё ради возврата)."""
    giver, taker, _item_id, deal_id = await _setup_agreed(api, sm, "+7999601000")
    assert (await _giver_confirm(api, deal_id, giver)).status_code == 200
    r = await api.post(
        f"/deals/{deal_id}/receiver-confirm",
        json={"condition_ok": False},
        headers=_auth(taker),
    )
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1  # сеттлмент как обычно
    async with sm() as s:
        penalty = await s.scalar(select(User.rating_penalty).where(User.id == giver))
    assert penalty == pytest.approx(0.15)  # condition_mismatch_penalty

    # Replay (идемпотентность): второй confirm с другим ответом штраф НЕ переигрывает.
    r2 = await api.post(
        f"/deals/{deal_id}/receiver-confirm",
        json={"condition_ok": False},
        headers=_auth(taker),
    )
    assert r2.status_code == 200
    async with sm() as s:
        penalty2 = await s.scalar(select(User.rating_penalty).where(User.id == giver))
    assert penalty2 == pytest.approx(0.15)  # не удвоился


async def test_condition_ok_no_penalty(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """«Да, всё ок» → штрафа нет; сеттлмент как раньше."""
    giver, taker, _item_id, deal_id = await _setup_agreed(api, sm, "+7999602000")
    assert (await _giver_confirm(api, deal_id, giver)).status_code == 200
    r = await api.post(
        f"/deals/{deal_id}/receiver-confirm",
        json={"condition_ok": True},
        headers=_auth(taker),
    )
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1
    async with sm() as s:
        penalty = await s.scalar(select(User.rating_penalty).where(User.id == giver))
    assert penalty == pytest.approx(0.0)


async def test_condition_legacy_empty_post_no_penalty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Старый клиент (пустой POST без тела) работает как раньше — обратная совместимость."""
    giver, taker, _item_id, deal_id = await _setup_agreed(api, sm, "+7999603000")
    assert (await _giver_confirm(api, deal_id, giver)).status_code == 200
    r = await api.post(f"/deals/{deal_id}/receiver-confirm", headers=_auth(taker))
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1
    async with sm() as s:
        penalty = await s.scalar(select(User.rating_penalty).where(User.id == giver))
    assert penalty == pytest.approx(0.0)
