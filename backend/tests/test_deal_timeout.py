"""Sprint 6: deal timeouts (T1c/T5/T6), user-cancel (T4a/T4b), cascade-delete (D-23), and
receiver reminders. Timeouts are tested by backdating accepted_at / giver_confirmed_at /
created_at into the past and calling the sweep functions directly (no ARQ runtime). Covers
idempotency (re-sweep → 0), freeze-on-DISPUTED, the worker-vs-T3 cross-path dedup, the cancel
penalty matrix + idempotency, cascade by-status, and the Valkey-NX reminder ladder."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from redis.asyncio import Redis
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
from app.services import deal_service
from app.services.points_service import apply_ledger_entry, atomic, get_balance


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники")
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


async def _request(api: httpx.AsyncClient, item_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/items/{item_id}/request", headers=_auth(uid))


async def _accept(api: httpx.AsyncClient, deal_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/accept", headers=_auth(uid))


async def _giver_confirm(api: httpx.AsyncClient, deal_id: int, uid: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/giver-confirm", headers=_auth(uid))


async def _backdate(
    sm: async_sessionmaker,
    deal_id: int,
    *,
    accepted: datetime | None = None,
    giver_confirmed: datetime | None = None,
    created: datetime | None = None,
) -> None:
    async with sm() as s, s.begin():
        deal = await s.get(Deal, deal_id, with_for_update=True)
        assert deal is not None
        if accepted is not None:
            deal.accepted_at = accepted
        if giver_confirmed is not None:
            deal.giver_confirmed_at = giver_confirmed
        if created is not None:
            deal.created_at = created


async def _count(sm: async_sessionmaker, user_id: int, tx_type: PointsTxType) -> int:
    async with sm() as s:
        stmt = select(func.count()).select_from(PT).where(
            PT.user_id == user_id, PT.type == tx_type
        )
        return int(await s.scalar(stmt) or 0)


def _hours_ago(h: int) -> datetime:
    return datetime.now(UTC) - timedelta(hours=h)


async def _agreed_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker, base: str, *, price: int = 7, grant: int = 9
) -> tuple[int, int, int]:
    """(giver, taker, deal_id) in AGREED."""
    giver = await _user(sm, f"{base}1")
    taker = await _user(sm, f"{base}2")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=price)
    await _grant(sm, taker, grant)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _accept(api, deal_id, giver)).status_code == 200
    return giver, taker, deal_id


# --- T1c · request accept-window timeout ------------------------------------------------


async def test_t1c_request_timeout(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver = await _user(sm, "+793000_01")
    taker = await _user(sm, "+793000_02")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    await _backdate(sm, deal_id, created=_hours_ago(7))  # past the 6h window

    swept = await deal_service.sweep_request_timeouts(sm, hours=6)
    assert len(swept) == 1 and swept[0].deal_id == deal_id
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        it = await s.get(Item, item)
        assert deal is not None and deal.status == DealStatus.CANCELLED
        assert it is not None and it.status == ItemStatus.ACTIVE  # back in the feed
    assert await _count(sm, taker, PointsTxType.HOLD) == 0  # no hold existed
    assert await _count(sm, taker, PointsTxType.RELEASE) == 0  # no journal row (T1c)
    # idempotent: re-sweep finds nothing
    assert await deal_service.sweep_request_timeouts(sm, hours=6) == []


# --- T5 · AGREED backstop ---------------------------------------------------------------


async def test_t5_agreed_backstop(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_1", price=7, grant=9)
    await _backdate(sm, deal_id, accepted=_hours_ago(73))

    swept = await deal_service.sweep_agreed_timeouts(sm, hours=72)
    assert len(swept) == 1
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        it = await s.get(Item, deal.item_id) if deal else None
        assert deal is not None and deal.status == DealStatus.CANCELLED
        assert it is not None and it.status == ItemStatus.ACTIVE
        assert await get_balance(s, taker) == 9  # HOLD released → fully refunded
        assert await get_balance(s, giver) == 0  # no CREDIT
        t = await s.get(User, taker)
        assert t is not None and t.rating_penalty == 0.05  # −0.05 unconditional (D-22)
    # idempotent
    assert await deal_service.sweep_agreed_timeouts(sm, hours=72) == []
    assert await _count(sm, taker, PointsTxType.RELEASE) == 1  # exactly one RELEASE


async def test_withdrawn_item_survives_t5_sweep(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Снятие вещи с живой AGREED → свип T5 через 72ч НЕ пишет второй RELEASE.

    Условие мержа, а не косметика. Ключи разные (`:cascade` против `:timeout`), поэтому дедуп
    журнала здесь не спасает: без защиты баллы напечатались бы из воздуха в append-only журнале,
    где откатить это уже нечем. И ломалось бы не в момент мержа, а тихо, через трое суток,
    в воркере, без единого действия пользователя."""
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_w1", price=7, grant=9)
    async with sm() as s:
        item_id = (await s.get(Deal, deal_id)).item_id  # type: ignore[union-attr]
    assert (await api.delete(f"/items/{item_id}", headers=_auth(giver))).status_code == 204
    await _backdate(sm, deal_id, accepted=_hours_ago(73))

    assert await deal_service.sweep_agreed_timeouts(sm, hours=72) == []
    async with sm() as s:
        assert await get_balance(s, taker) == 9  # ровно один возврат, не два
        row = await s.get(Item, item_id)
        assert row is not None and row.status == ItemStatus.WITHDRAWN  # не воскресла в ACTIVE
    assert await _count(sm, taker, PointsTxType.RELEASE) == 1


async def test_withdrawn_item_never_auto_settles(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Снятие вещи после «Я отдала» → авто-зачёт T6 НЕ начисляет CREDIT и НЕ ставит HANDED_OVER.

    Без защиты снятая вещь попадала бы в ЧИСЛИТЕЛЬ 72ч-ликвидности — точная инверсия того, ради
    чего WITHDRAWN и заводился."""
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_w2", price=7, grant=9)
    await _giver_confirm(api, deal_id, giver)
    async with sm() as s:
        item_id = (await s.get(Deal, deal_id)).item_id  # type: ignore[union-attr]
    assert (await api.delete(f"/items/{item_id}", headers=_auth(giver))).status_code == 204
    await _backdate(sm, deal_id, giver_confirmed=_hours_ago(73))

    assert await deal_service.sweep_giver_confirmed_timeouts(sm, hours=72) == []
    async with sm() as s:
        assert await get_balance(s, giver) == 0  # фантомного CREDIT нет
        row = await s.get(Item, item_id)
        assert row is not None and row.status == ItemStatus.WITHDRAWN
        t = await s.get(User, taker)
        assert t is not None and t.rating_penalty == 0.0  # получательница ни при чём (D-23)


async def test_t5_frozen_on_disputed(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_2")
    await _backdate(sm, deal_id, accepted=_hours_ago(73))
    await api.post(f"/deals/{deal_id}/dispute", headers=_auth(taker))  # T7 wins the race
    assert await deal_service.sweep_agreed_timeouts(sm, hours=72) == []  # frozen, no-op
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status == DealStatus.DISPUTED  # untouched


# --- T6 · GIVER_CONFIRMED auto-settle ---------------------------------------------------


async def test_t6_auto_settle(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_3", price=7, grant=9)
    await _giver_confirm(api, deal_id, giver)
    await _backdate(sm, deal_id, giver_confirmed=_hours_ago(73))

    swept = await deal_service.sweep_giver_confirmed_timeouts(sm, hours=72)
    assert len(swept) == 1
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        it = await s.get(Item, deal.item_id) if deal else None
        assert deal is not None and deal.status == DealStatus.COMPLETED
        assert it is not None and it.status == ItemStatus.HANDED_OVER
        assert await get_balance(s, giver) == 7  # CREDIT in the giver's favour
        t = await s.get(User, taker)
        assert t is not None and t.rating_penalty == 0.0  # receiver neutral (owner-lock)
    assert await deal_service.sweep_giver_confirmed_timeouts(sm, hours=72) == []  # idempotent
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1


async def test_t6_frozen_on_disputed(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_4")
    await _giver_confirm(api, deal_id, giver)
    await _backdate(sm, deal_id, giver_confirmed=_hours_ago(73))
    await api.post(f"/deals/{deal_id}/dispute", headers=_auth(giver))
    assert await deal_service.sweep_giver_confirmed_timeouts(sm, hours=72) == []
    assert await _count(sm, giver, PointsTxType.CREDIT) == 0  # no settlement under dispute


async def test_t6_after_t3_no_double_credit(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """T3 (manual receiver-confirm) settles; a later T6 sweep on the same deal is a no-op
    (status guard) → exactly one CREDIT (cross-path dedup, D-26)."""
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_5")
    await _giver_confirm(api, deal_id, giver)
    await api.post(f"/deals/{deal_id}/receiver-confirm", headers=_auth(taker))  # COMPLETED via T3
    await _backdate(sm, deal_id, giver_confirmed=_hours_ago(73))
    assert await deal_service.sweep_giver_confirmed_timeouts(sm, hours=72) == []  # already done
    assert await _count(sm, giver, PointsTxType.CREDIT) == 1


# --- T4a / T4b · user-cancel ------------------------------------------------------------


async def test_cancel_t4a_giver(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """Первая честная отмена до встречи — в пределах квоты: без штрафа и мимо знаменателя.

    Раньше здесь ожидался −0.1 безусловно. Владелец 2026-08-03: наказывать за то, что живая
    жизнь один раз не сложилась, нельзя — но и совсем без предела нельзя, иначе серийная
    отвальщица держит ★5.0. Отсюда квота: сверхквотные отмены штрафуются как прежде
    (см. test_cancel_beyond_quota_penalised)."""
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_6", price=7, grant=9)
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    async with sm() as s:
        assert await get_balance(s, taker) == 9  # released
        assert await get_balance(s, giver) == 0  # no CREDIT
        g = await s.get(User, giver)
        assert g is not None and g.rating_penalty == 0.0
        deal = await s.get(Deal, deal_id)
        assert deal is not None
        assert deal.cancelled_by == giver
        assert deal.cancel_reason == DealCancelReason.USER_CANCEL_PRE_MEET
        assert deal.rating_exempt is True


async def test_cancel_t4a_receiver(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_7")
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(taker))
    assert r.status_code == 200
    async with sm() as s:
        t = await s.get(User, taker)
        assert t is not None and t.rating_penalty == 0.0  # в пределах квоты
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.cancelled_by == taker


async def test_cancel_beyond_quota_penalised(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Сверх квоты отмена снова стоит рейтинга — иначе «бесплатно всегда» = ★5.0 у той,
    кто сорвала сорок сделок."""
    quota = get_settings().free_cancels_quota
    giver = await _user(sm, "+793000_q1")
    cid = await _category(sm)
    seen: list[bool] = []
    for i in range(quota + 1):
        taker = await _user(sm, f"+793000_q2{i}")
        item = await _item(sm, giver, cid, price=7)
        await _grant(sm, taker, 9)
        deal_id = (await _request(api, item, taker)).json()["id"]
        await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver))
        assert (
            await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))
        ).status_code == 200
        async with sm() as s:
            deal = await s.get(Deal, deal_id)
            assert deal is not None
            seen.append(deal.rating_exempt)
    assert seen == [True] * quota + [False]  # квота исчерпана ровно на (quota+1)-й
    async with sm() as s:
        g = await s.get(User, giver)
        assert g is not None
        assert g.rating_penalty == get_settings().giver_cancel_penalty  # ровно за сверхквотную


async def test_counterparty_cancel_leaves_my_rating_clean(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Чужая отмена не идёт в МОЙ знаменатель. Раньше сорванная сделка засчитывалась обеим
    сторонам, и человек с 7 отданными вещами и 3 чужими отвалами читался троечником."""
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_q3", price=7, grant=9)
    assert (await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))).status_code == 200
    async with sm() as s:
        t = await s.get(User, taker)
        assert t is not None
        assert t.rating_penalty == 0.0
        assert t.rating == 4.0  # холодный старт, а не просадка за чужой поступок


async def test_cancel_t4b_receiver_ok(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_8")
    await _giver_confirm(api, deal_id, giver)
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(taker))  # T4b: receiver can
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"


async def test_giver_cancel_after_giver_confirmed_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_9")
    await _giver_confirm(api, deal_id, giver)
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))  # T4b: giver can't
    assert r.status_code == 422 and r.json()["error"] == "giver_cannot_cancel"


async def test_cancel_idempotent_single_penalty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_a")
    assert (await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))).status_code == 200
    r2 = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(giver))  # double-tap
    assert r2.status_code == 200 and r2.json()["status"] == "CANCELLED"
    async with sm() as s:
        g = await s.get(User, giver)
        # В пределах квоты штрафа нет вовсе; инвариант идемпотентности проверяем по журналу
        # и по тому, что вторая отмена не съела вторую единицу квоты.
        assert g is not None and g.rating_penalty == 0.0
        n_exempt = await s.scalar(
            select(func.count())
            .select_from(Deal)
            .where(Deal.cancelled_by == giver, Deal.rating_exempt.is_(True))
        )
        assert n_exempt == 1
    assert await _count(sm, taker, PointsTxType.RELEASE) == 1


async def test_cancel_not_participant_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_b")
    intruder = await _user(sm, "+793000_b9")
    r = await api.post(f"/deals/{deal_id}/cancel", headers=_auth(intruder))
    assert r.status_code == 404


# --- D-23 · cascade delete --------------------------------------------------------------


async def test_cascade_delete_with_requested_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+793000_c1")
    taker = await _user(sm, "+793000_c2")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    await _request(api, item, taker)  # REQUESTED deal
    r = await api.delete(f"/items/{item}", headers=_auth(giver))
    assert r.status_code == 204
    async with sm() as s:
        row = await s.get(Item, item)
        assert row is not None and row.status == ItemStatus.WITHDRAWN  # строка живёт (метрика)
        deal = (await s.scalars(select(Deal).where(Deal.item_id == item))).one()
        assert deal.status == DealStatus.CANCELLED  # закрыта явно, а не унесена каскадом FK
        assert deal.cancel_reason == DealCancelReason.OWNER_WITHDREW
    assert await _count(sm, taker, PointsTxType.RELEASE) == 0  # no hold existed → no journal


async def test_cascade_agreed_releases_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_d", price=7, grant=9)
    async with sm() as s:
        item_id = (await s.get(Deal, deal_id)).item_id  # type: ignore[union-attr]
    r = await api.delete(f"/items/{item_id}", headers=_auth(giver))
    assert r.status_code == 204
    async with sm() as s:
        row = await s.get(Item, item_id)
        assert row is not None and row.status == ItemStatus.WITHDRAWN
        assert await get_balance(s, taker) == 9  # HOLD released by cascade
        assert await get_balance(s, giver) == 0  # no CREDIT
        t = await s.get(User, taker)
        assert t is not None and t.rating_penalty == 0.0  # cascade not the receiver's fault
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status == DealStatus.CANCELLED


async def test_cascade_disputed_blocks_delete_423(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_e")
    await api.post(f"/deals/{deal_id}/dispute", headers=_auth(taker))
    async with sm() as s:
        item_id = (await s.get(Deal, deal_id)).item_id  # type: ignore[union-attr]
    r = await api.delete(f"/items/{item_id}", headers=_auth(giver))
    assert r.status_code == 423 and r.json()["error"] == "item_locked"
    async with sm() as s:
        assert await s.get(Item, item_id) is not None  # NOT deleted (audit trail kept)


# --- reminders (Valkey-NX, highest-passed, no backfill) ---------------------------------


async def test_reminders_nx_and_highest_passed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_f")
    await _giver_confirm(api, deal_id, giver)
    redis: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        tps = [4, 24, 48, 71]
        # 5h elapsed → only T+4 due
        await _backdate(sm, deal_id, giver_confirmed=_hours_ago(5))
        due = await deal_service.due_reminders(sm, redis, timepoints=tps)
        assert [d.timepoint for d in due] == [4]
        # re-run immediately → NX dedup, nothing
        assert await deal_service.due_reminders(sm, redis, timepoints=tps) == []
        # jump to 50h → highest passed is 48 (not a flood of 24+48)
        await _backdate(sm, deal_id, giver_confirmed=_hours_ago(50))
        due2 = await deal_service.due_reminders(sm, redis, timepoints=tps)
        assert [d.timepoint for d in due2] == [48]
    finally:
        await redis.aclose()


# --- config lever -----------------------------------------------------------------------


async def test_timeout_config_lever(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver, taker, deal_id = await _agreed_deal(api, sm, "+793000_g")
    await _backdate(sm, deal_id, accepted=_hours_ago(2))  # 2h old
    assert await deal_service.sweep_agreed_timeouts(sm, hours=100) == []  # threshold not reached
    swept = await deal_service.sweep_agreed_timeouts(sm, hours=1)  # tighter threshold trips it
    assert len(swept) == 1
