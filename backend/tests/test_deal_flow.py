"""Sprint 4 pivot: Favorites + Request/Accept-gate + Deal (D-18..D-23). Covers the
request → accept/decline transitions (T1a–T1c): NO hold at request, atomic
hold-on-accept, single-slot first-come race, insufficient-at-accept rollback,
idempotency, IDOR-safe accept, and the held recompute against the Deal."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealCancelReason,
    DealStatus,
    ItemCondition,
    ItemStatus,
    PointsTxType,
)
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services.points_service import (
    apply_ledger_entry,
    atomic,
    get_balance,
    get_balance_detail,
)

# AsyncSession import omitted: helpers only need the sessionmaker type.


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker,
    owner_id: int,
    category_id: int,
    *,
    price: int = 7,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=status,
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


async def _decline(api: httpx.AsyncClient, deal_id: int, giver_id: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/decline", headers=_auth(giver_id))


async def _holds(sm: async_sessionmaker, user_id: int) -> list[int]:
    async with sm() as s:
        rows = await s.scalars(
            select(PT.amount).where(PT.user_id == user_id, PT.type == PointsTxType.HOLD)
        )
        return list(rows)


# --- request (T1a): no hold, item leaves the feed -------------------------------------


async def test_request_creates_requested_deal_no_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000001")
    taker = await _user(sm, "+791000002")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    r = await _request(api, item, taker)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "REQUESTED" and body["item_id"] == item
    assert await _holds(sm, taker) == []  # NO hold at request — only on accept
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.PENDING_ACCEPTANCE
        deal = await s.get(Deal, body["id"])
        assert deal is not None
        assert deal.status == DealStatus.REQUESTED
        assert deal.receiver_id == taker and deal.giver_id == giver


async def test_request_insufficient_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # B-17 (gate PM+BA): «баллы как тормоз» on the request itself — no balls, no grab (§5.3.1).
    giver = await _user(sm, "+791000201")
    taker = await _user(sm, "+791000202")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 3)  # < 7

    r = await _request(api, item, taker)
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"
    assert "7" in r.json()["message"] and "3" in r.json()["message"]  # «Нужно 7…, у тебя 3»
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # untouched, still in the feed
        n = await s.scalar(select(func.count()).select_from(Deal).where(Deal.item_id == item))
        assert n == 0  # no deal created


async def test_request_zero_balance_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000211")
    taker = await _user(sm, "+791000212")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)  # taker has 0 balls

    r = await _request(api, item, taker)
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"


async def test_request_exact_balance_ok(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000221")
    taker = await _user(sm, "+791000222")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 7)  # exactly enough

    r = await _request(api, item, taker)
    assert r.status_code == 200 and r.json()["status"] == "REQUESTED"
    assert await _holds(sm, taker) == []  # read-only check → no hold at request
    async with sm() as s:
        assert await get_balance(s, taker) == 7  # balance unchanged


async def test_request_overcommit_blocked_by_pending_requests(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # D-97 (gate PM+BA): у REQUESTED холда нет, но цены живых заявок резервируются гардом —
    # available = balance − Σ REQUESTED. Вторая заявка «в пределах баланса» больше не проходит.
    giver_a = await _user(sm, "+791000601")
    giver_b = await _user(sm, "+791000602")
    taker = await _user(sm, "+791000603")
    cid = await _category(sm)
    item_a = await _item(sm, giver_a, cid, price=7)
    item_b = await _item(sm, giver_b, cid, price=7)
    await _grant(sm, taker, 10)  # хватает на одну, не на две

    r1 = await _request(api, item_a, taker)
    assert r1.status_code == 200, r1.text

    r2 = await _request(api, item_b, taker)
    assert r2.status_code == 422 and r2.json()["error"] == "insufficient_points"
    # Эффективный остаток + пояснение про занятые заявками баллы (BA-гейт: не голая цифра,
    # противоречащая профилю).
    assert "3" in r2.json()["message"] and "в других заявках" in r2.json()["message"]
    async with sm() as s:
        it_b = await s.get(Item, item_b)
        assert it_b is not None and it_b.status == ItemStatus.ACTIVE
        # committed виден в балансовой детализации (профиль не противоречит тосту).
        available, held, committed = await get_balance_detail(s, taker)
        assert (available, held, committed) == (10, 0, 7)


async def _withdraw(api: httpx.AsyncClient, deal_id: int, user_id: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/withdraw", headers=_auth(user_id))


async def test_withdraw_frees_commit_and_returns_item(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # T1d (D-97): отзыв заявки получателем — без журнала, без штрафа, вещь назад в ленту,
    # резерв overcommit-гарда освобождается.
    giver_a = await _user(sm, "+791000611")
    giver_b = await _user(sm, "+791000612")
    taker = await _user(sm, "+791000613")
    cid = await _category(sm)
    item_a = await _item(sm, giver_a, cid, price=7)
    item_b = await _item(sm, giver_b, cid, price=7)
    await _grant(sm, taker, 10)

    deal_a = (await _request(api, item_a, taker)).json()["id"]
    assert (await _request(api, item_b, taker)).status_code == 422  # резерв занят

    r = await _withdraw(api, deal_a, taker)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    async with sm() as s:
        deal = await s.get(Deal, deal_a)
        assert deal is not None
        assert deal.cancel_reason == DealCancelReason.RECEIVER_WITHDRAW
        assert deal.cancelled_by == taker
        it_a = await s.get(Item, item_a)
        assert it_a is not None and it_a.status == ItemStatus.ACTIVE  # назад в ленту
        assert await get_balance(s, taker) == 10  # журнал пуст — баллы не двигались
    assert await _holds(sm, taker) == []

    # Резерв освободился → вторая заявка проходит; та же вещь re-claimable в т.ч. тем же юзером.
    assert (await _request(api, item_b, taker)).status_code == 200
    assert (await _request(api, item_a, taker)).status_code == 422  # 10 − 7 < 7 — честный гард


async def test_withdraw_only_receiver_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000621")
    taker = await _user(sm, "+791000622")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    # Владелец отзыв не дёргает — у него decline; анти-IDOR: чужой/не-receiver видит 404.
    r = await _withdraw(api, deal_id, giver)
    assert r.status_code == 404


async def test_withdraw_idempotent_preserves_foreign_reason(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # Гонка с decline/таймаутом: поздний withdraw НЕ переписывает уже проставленную причину
    # (идемпотентный шорткат ДО записи reason — BA-гейт).
    giver = await _user(sm, "+791000631")
    taker = await _user(sm, "+791000632")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _decline(api, deal_id, giver)).status_code == 200

    r = await _withdraw(api, deal_id, taker)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.cancel_reason == DealCancelReason.GIVER_DECLINE


async def test_withdraw_after_accept_409(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000641")
    taker = await _user(sm, "+791000642")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _accept(api, deal_id, giver)).status_code == 200
    r = await _withdraw(api, deal_id, taker)
    assert r.status_code == 409 and r.json()["error"] == "deal_not_requested"


async def test_request_self_422(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    owner = await _user(sm, "+791000011")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await _request(api, item, owner)
    assert r.status_code == 422 and r.json()["error"] == "self_request"


async def test_request_twice_409(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver = await _user(sm, "+791000021")
    a = await _user(sm, "+791000022")
    b = await _user(sm, "+791000023")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    await _grant(sm, b, 9)
    assert (await _request(api, item, a)).status_code == 200
    r = await _request(api, item, b)
    assert r.status_code == 409
    assert r.json()["error"] in ("already_requested", "item_not_available")


async def test_request_race_single_slot(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000031")
    a = await _user(sm, "+791000032")
    b = await _user(sm, "+791000033")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    await _grant(sm, b, 9)

    rs = await asyncio.gather(_request(api, item, a), _request(api, item, b))
    assert sorted(r.status_code for r in rs) == [200, 409]  # exactly one wins
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(Deal)
            .where(Deal.item_id == item, Deal.status != DealStatus.CANCELLED)
        )
        assert n == 1  # exactly one live deal


# --- accept (T1b): hold + reserve -----------------------------------------------------


async def test_accept_holds_and_reserves(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000041")
    taker = await _user(sm, "+791000042")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    r = await _accept(api, deal_id, giver)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "AGREED"
    assert await _holds(sm, taker) == [-7]  # hold placed now
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.RESERVED
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status == DealStatus.AGREED
        assert deal.accepted_at is not None
        available, held, _committed = await get_balance_detail(s, taker)
        assert (available, held) == (2, 7)  # 9 − 7 held by the Deal


async def test_accept_backstop_independent_of_request_check(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # B-17 backstop (BA): the request-time check passes, but the balance DROPS while the request
    # waits (D-97 закрывает только overcommit заявками; просадку журналом — например, админский
    # DEBIT-штраф — ловит именно accept-time check). Regression: do NOT remove the accept check
    # just because request now guards too.
    giver = await _user(sm, "+791000051")
    taker = await _user(sm, "+791000052")
    cid = await _category(sm)
    item_x = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_x = (await _request(api, item_x, taker)).json()["id"]  # 9 ≥ 7 → OK
    async with atomic(sm) as s:  # баланс проседает, пока заявка ждёт (админ-DEBIT, D-07)
        await apply_ledger_entry(
            s,
            user_id=taker,
            tx_type=PointsTxType.DEBIT,
            amount=-8,
            idempotency_key=f"test-debit:{taker}",
        )

    r = await _accept(api, deal_x, giver)
    assert r.status_code == 422 and r.json()["error"] == "receiver_insufficient"
    assert await _holds(sm, taker) == []  # no hold placed by the failed accept
    async with sm() as s:
        it = await s.get(Item, item_x)
        assert it is not None and it.status == ItemStatus.ACTIVE  # X back in the feed
        deal = await s.get(Deal, deal_x)
        assert deal is not None and deal.status == DealStatus.CANCELLED
        assert deal.cancel_reason == DealCancelReason.INSUFFICIENT_BALANCE
        assert await get_balance(s, taker) == 1  # 9 − 8 debit; untouched by the failed accept


async def test_accept_not_giver_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000061")
    taker = await _user(sm, "+791000062")
    intruder = await _user(sm, "+791000063")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    r = await _accept(api, deal_id, intruder)  # not the giver
    assert r.status_code == 404


async def test_accept_idempotent_single_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000071")
    taker = await _user(sm, "+791000072")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _accept(api, deal_id, giver)).status_code == 200
    r2 = await _accept(api, deal_id, giver)  # retry
    assert r2.status_code == 200 and r2.json()["status"] == "AGREED"
    assert await _holds(sm, taker) == [-7]  # exactly one hold


# --- decline (T1c): item back, no penalty, single-slot frees --------------------------


async def test_decline_returns_item_no_penalty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000081")
    taker = await _user(sm, "+791000082")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    r = await _decline(api, deal_id, giver)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert await _holds(sm, taker) == []  # no hold ever existed → nothing to release
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE
        n = await s.scalar(select(func.count()).select_from(PT).where(PT.user_id == taker))
        assert n == 1  # only the signup grant — no RELEASE written


async def test_decline_ws_names_the_item(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Тост об отказе прилетает получателю на ЛЮБОЙ экран, поэтому событие обязано нести
    название: без него «Эту вещь пока не отдают» указывает в пустоту (owner 2026-08-10).
    Без этого теста поле однажды тихо исчезнет из payload'а, и заметит это только человек."""
    from app.ws.manager import manager

    sent: list[tuple[int, dict[str, object]]] = []

    async def _record(user_id: int, payload: dict[str, object]) -> None:
        sent.append((user_id, payload))

    monkeypatch.setattr(manager, "send_to_user", _record)
    giver = await _user(sm, "+791000091")
    taker = await _user(sm, "+791000092")
    item = await _item(sm, giver, await _category(sm))
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    sent.clear()  # интересует только веер отказа, не заявки

    assert (await _decline(api, deal_id, giver)).status_code == 200
    declined = [p for (u, p) in sent if p.get("type") == "deal:declined" and u == taker]
    assert len(declined) == 1
    assert declined[0]["item_title"] == "Платье"


async def test_decline_then_rerequest(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000091")
    a = await _user(sm, "+791000092")
    b = await _user(sm, "+791000093")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    await _grant(sm, b, 9)
    deal_id = (await _request(api, item, a)).json()["id"]
    await _decline(api, deal_id, giver)
    r = await _request(api, item, b)  # single-slot freed after CANCELLED
    assert r.status_code == 200 and r.json()["status"] == "REQUESTED"


# --- rate limit (D-04, moved from swipe to request) -----------------------------------


async def test_request_rate_limit_429(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "swipe_burst_user_per_window", 2)  # tiny burst
    giver = await _user(sm, "+791000101")
    taker = await _user(sm, "+791000102")
    cid = await _category(sm)
    await _grant(sm, taker, 21)  # D-97: живые заявки резервируют цену → нужно 3 × 7
    items = [await _item(sm, giver, cid) for _ in range(3)]
    codes = [(await _request(api, it, taker)).status_code for it in items]
    assert codes == [200, 200, 429]  # 3rd trips the burst window


# --- concurrent accept (D-07-equivalent: exactly one hold) -----------------------------


async def test_concurrent_accept_single_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000231")
    taker = await _user(sm, "+791000232")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    rs = await asyncio.gather(_accept(api, deal_id, giver), _accept(api, deal_id, giver))
    assert all(r.status_code == 200 for r in rs)  # idempotent under the race
    assert await _holds(sm, taker) == [-7]  # exactly one hold despite two accepts


# --- item withdrawal (D-23: Sprint-6 cascade replaced the interim 423-on-any-deal guard) ---
# Full by-status cascade behaviour is covered in test_deal_timeout.py; here we just pin that a
# REQUESTED deal no longer BLOCKS deletion (it auto-declines + cascades → 204).


async def test_delete_item_with_requested_deal_cascades(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Снятие вещи с живой заявкой закрывает сделку, но СТРОКУ ВЕЩИ ОСТАВЛЯЕТ.

    Раньше здесь стоял `assert ... is None`: вещь удалялась физически. Это молча ломало метрику
    №1 — 72ч-ликвидность считает `count(*) FROM items WHERE activated_at IS NOT NULL`, поэтому
    снятая вещь исчезала из ЗНАМЕНАТЕЛЯ, и каждый развалившийся кейс улучшал график."""
    giver = await _user(sm, "+791000241")
    taker = await _user(sm, "+791000242")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    await _request(api, item, taker)  # live REQUESTED deal — no longer blocks (D-23)
    r = await api.delete(f"/items/{item}", headers=_auth(giver))
    assert r.status_code == 204
    async with sm() as s:
        row = await s.get(Item, item)
        assert row is not None
        assert row.status == ItemStatus.WITHDRAWN
        assert row.terminal_at is not None  # ретеншн заберёт фото и точные координаты
        deal = (await s.scalars(select(Deal).where(Deal.item_id == item))).one()
        assert deal.status == DealStatus.CANCELLED
        assert deal.cancelled_by == giver
        assert deal.cancel_reason == DealCancelReason.OWNER_WITHDREW
    # Вещь снята → её больше не видно ни владелице, ни по прямой ссылке.
    assert (await api.get(f"/items/{item}", headers=_auth(giver))).status_code == 404
    mine = await api.get("/items/mine", headers=_auth(giver))
    assert [i["id"] for i in mine.json()] == []


async def test_resubmit_blocked_while_deal_is_live(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Вещь в живой сделке править нельзя (правило владельца 2026-08-03) — и проверяется это по
    СДЕЛКАМ, а не по статусу вещи.

    Статус умеет врать: ночной автоскрыватель выбирал ACTIVE, а обновлял по id без предиката, и
    заявка, прилетевшая между выборкой и апдейтом, затиралась в NEEDS_REVIEW прямо под живой
    сделкой. Здесь эта гонка воспроизведена руками — правкой статуса в обход. Раньше resubmit
    пускал такую строку (проверки на сделку в нём не было вообще) и обнулял ей цену, после чего
    все три пути возврата ломались и баллы получательницы замерзали навсегда."""
    giver = await _user(sm, "+791000271")
    taker = await _user(sm, "+791000272")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver))).status_code == 200

    # Имитируем последствие гонки: статус вещи разъехался с реальностью, сделка жива.
    async with sm() as s, s.begin():
        row = await s.get(Item, item)
        assert row is not None
        row.status = ItemStatus.NEEDS_REVIEW

    from app.core.errors import AppError
    from app.services.item_service import resubmit_item

    async with sm() as s:
        try:
            await resubmit_item(
                s,
                item_id=item,
                owner_id=giver,
                photos_raw=None,
                storage=None,  # type: ignore[arg-type]  # до работы с хранилищем не доходит
                max_dim=1200,
                max_resubmits=3,
                title="Другое название",
            )
        except AppError as exc:
            assert exc.error == "item_in_deal", exc.error
        else:
            raise AssertionError("resubmit пустил вещь с живой сделкой")
    async with sm() as s:
        row = await s.get(Item, item)
        assert row is not None and row.price_points is not None  # цену не обнулили


async def test_delete_item_ok_when_no_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    owner = await _user(sm, "+791000251")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await api.delete(f"/items/{item}", headers=_auth(owner))
    assert r.status_code == 204
    async with sm() as s:
        row = await s.get(Item, item)
        assert row is not None and row.status == ItemStatus.WITHDRAWN
    # Идемпотентность: повторное снятие не падает и ничего не дублирует.
    assert (await api.delete(f"/items/{item}", headers=_auth(owner))).status_code == 204


async def test_delete_item_not_owner_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    owner = await _user(sm, "+791000261")
    other = await _user(sm, "+791000262")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await api.delete(f"/items/{item}", headers=_auth(other))
    assert r.status_code == 404
    async with sm() as s:
        assert await s.get(Item, item) is not None



# --- incoming requests: countdown + trust contract (A / D-39 / D-13) -------------------


async def test_incoming_requests_exposes_countdown_and_trust(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """GET /deals/incoming surfaces my pending requests with the deal's created_at (accept-window
    countdown, D-39) and the requester's COMPLETED-deal count for the «★ x.x (N сделок)» trust
    line (D-13). These feed the giver's accept-card whether it's surfaced live (WS) or refetched."""
    giver = await _user(sm, "+791000401")
    taker = await _user(sm, "+791000402")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    r = await _request(api, item, taker)
    assert r.status_code == 200
    deal_id = r.json()["id"]

    resp = await api.get("/deals/incoming", headers=_auth(giver))
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1
    row = rows[0]
    assert row["deal_id"] == deal_id
    assert row["created_at"]  # ISO timestamp present → drives the «осталось ~Xч» countdown
    assert row["requester"]["id"] == taker
    assert row["requester"]["deal_count"] == 0  # a first-time taker → «пока без сделок»


async def test_my_deals_requested_row_carries_created_at(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """GET /deals exposes created_at on the REQUESTED row so the giver's DealRow can show the
    «осталось ~Xч» countdown without opening the accept-card (D-39)."""
    giver = await _user(sm, "+791000411")
    taker = await _user(sm, "+791000412")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    await _request(api, item, taker)

    resp = await api.get("/deals", headers=_auth(giver))
    assert resp.status_code == 200
    deals = resp.json()
    assert len(deals) == 1
    assert deals[0]["status"] == "REQUESTED"
    assert deals[0]["created_at"]  # populated on the list endpoint


async def test_my_deals_row_carries_item_group_key(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """D-83 §5.3: GET /deals отдаёт type-group вещи, чтобы клиент разложил сделки по слоям
    ЗАГОЛОВКАМИ секций. Обе стороны видят одно и то же значение — слой у сделки один, ролей две.

    Именно группировка, не фильтрация: сделка вне видимого слоя всё равно тикает и через 72 ч
    гасится по T5 со штрафом получателю (D-22). Поле — подпись, а не выключатель."""
    giver = await _user(sm, "+791000421")
    taker = await _user(sm, "+791000422")
    async with sm() as s, s.begin():
        c = Category(key="KIDS_TOPS", name="Детский верх", base_price_points=3, group_key="KIDS")
        s.add(c)
        await s.flush()
        cid = c.id
    item = await _item(sm, giver, cid, price=3)
    await _grant(sm, taker, 9)
    await _request(api, item, taker)

    for uid in (giver, taker):
        resp = await api.get("/deals", headers=_auth(uid))
        assert resp.status_code == 200
        rows = resp.json()
        assert len(rows) == 1
        assert rows[0]["item_group_key"] == "KIDS"


# --- counterparty profile in a deal (D-40) --------------------------------------------


async def _agreed_deal(api: httpx.AsyncClient, sm: async_sessionmaker, g: int, t: int) -> int:
    """Helper: take an item from REQUESTED → AGREED (giver g, taker t funded). Returns deal id."""
    cid = await _category(sm)
    item = await _item(sm, g, cid, price=7)
    await _grant(sm, t, 9)
    deal_id = (await _request(api, item, t)).json()["id"]
    await _accept(api, deal_id, g)
    return deal_id


async def test_partner_visible_both_sides_on_agreed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000501")
    taker = await _user(sm, "+791000502")
    deal_id = await _agreed_deal(api, sm, giver, taker)
    # giver sees taker
    g = await api.get(f"/deals/{deal_id}/partner", headers=_auth(giver))
    assert g.status_code == 200
    assert g.json()["id"] == taker
    assert g.json()["deal_count"] == 0 and g.json()["is_deleted"] is False
    # taker sees giver (symmetric)
    t = await api.get(f"/deals/{deal_id}/partner", headers=_auth(taker))
    assert t.status_code == 200 and t.json()["id"] == giver


async def test_partner_404_for_non_participant(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000511")
    taker = await _user(sm, "+791000512")
    other = await _user(sm, "+791000513")
    deal_id = await _agreed_deal(api, sm, giver, taker)
    r = await api.get(f"/deals/{deal_id}/partner", headers=_auth(other))
    assert r.status_code == 404


async def test_partner_404_on_requested(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver = await _user(sm, "+791000521")
    taker = await _user(sm, "+791000522")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]  # REQUESTED, not accepted
    r = await api.get(f"/deals/{deal_id}/partner", headers=_auth(taker))
    assert r.status_code == 404


async def test_partner_404_after_cancelled(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000531")
    taker = await _user(sm, "+791000532")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    await _decline(api, deal_id, giver)  # → CANCELLED
    r = await api.get(f"/deals/{deal_id}/partner", headers=_auth(taker))
    assert r.status_code == 404


async def test_partner_soft_deleted_is_masked(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    from datetime import UTC, datetime

    giver = await _user(sm, "+791000541")
    taker = await _user(sm, "+791000542")
    deal_id = await _agreed_deal(api, sm, giver, taker)
    async with sm() as s, s.begin():
        u = await s.get(User, taker)
        assert u is not None
        u.deleted_at = datetime.now(UTC)
        u.name = None
        u.avatar_url = None
    r = await api.get(f"/deals/{deal_id}/partner", headers=_auth(giver))
    assert r.status_code == 200
    assert r.json()["is_deleted"] is True and r.json()["name"] is None


async def test_request_unique_backstop_on_stale_completed_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """QS-M14 (B-65): uq_deal_live_item covers status<>CANCELLED (incl. COMPLETED); request()'s
    pre-check only scans _LIVE (excludes COMPLETED). A non-CANCELLED deal the pre-check misses must
    surface as a clean 409, not a 500 — this deterministically forces the flush() IntegrityError."""
    g = await _user(sm, "+79990009001")
    r1 = await _user(sm, "+79990009002")
    r2 = await _user(sm, "+79990009003")
    cid = await _category(sm)
    item = await _item(sm, g, cid, price=7)  # ACTIVE
    await _grant(sm, r2, 9)
    # A stale COMPLETED deal on the still-ACTIVE item: NOT in _LIVE (pre-check misses it) but IN the
    # partial unique index (status<>CANCELLED). r2's request will trip the index at flush().
    async with sm() as s, s.begin():
        s.add(Deal(item_id=item, giver_id=g, receiver_id=r1, status=DealStatus.COMPLETED))
    resp = await _request(api, item, r2)
    assert resp.status_code == 409 and resp.json()["error"] == "already_requested"


# --- B-85: заявка на вещь ушедшего владельца (гейт-прогон 2026-08-30) -----------------


async def test_request_on_item_of_deleted_owner_is_409(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Пишущий путь не проверял, жив ли владелец, — и заявка создавалась в пустоту.

    Цена молчания: вещь уходила в PENDING_ACCEPTANCE (то есть из ленты у ВСЕХ), у заявителя
    резервировалась цена овер-коммит-гардом (D-97), и он досиживал до T1c-таймаута ради
    гарантированного отказа — принять заявку было некому (хозяйка получает 403 в `deps`).
    Читающие ручки такие вещи с B-85 фильтруют, но карточка могла приехать из избранного,
    старого пуша или дип-линка, поэтому ручка обязана быть верной сама по себе.
    """
    from datetime import UTC, datetime

    giver = await _user(sm, "+791000601")
    taker = await _user(sm, "+791000602")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    async with sm() as s, s.begin():
        u = await s.get(User, giver)
        assert u is not None
        u.deleted_at = datetime.now(UTC)  # мягко: строка `users` и ACTIVE-вещь остаются

    r = await _request(api, item, taker)

    assert r.status_code == 409 and r.json()["error"] == "owner_unavailable"
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(Deal)) == 0
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # вещь из ленты НЕ выдернута
    # И цена не зарезервирована овер-коммит-гардом: committed остался нулём.
    async with sm() as s:
        _available, _held, committed = await get_balance_detail(s, taker)
    assert committed == 0
