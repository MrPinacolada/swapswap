"""D-59: пост-спор для авто-закрытых сделок (T6).

Только settled_by=AUTO, окно от settled_at, деньги/статус при открытии не трогаются;
вердикт fraud_confirmed → DEBIT обманщику (пол на нуле) + RELEASE получателю + D-22
штраф/бан + фрод выпадает из completed-числителя рейтинга. One-shot после вердикта.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealSettledBy, ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services import deal_service, rating_service
from app.services.points_service import apply_ledger_entry, atomic, get_balance

PRICE = 7


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


async def _auto_settled_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker, *, tag: str
) -> tuple[int, int, int]:
    """Полный путь до T6-авто-закрытия: request → accept → giver-confirm → sweep(hours=0).
    Возвращает (deal_id, giver_id, receiver_id)."""
    giver = await _user(sm, f"+7999{tag}01")
    receiver = await _user(sm, f"+7999{tag}02")
    async with sm() as s, s.begin():
        c = Category(key=f"DRESSES_{tag}", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        it = Item(
            owner_id=giver,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=PRICE,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item_id = it.id
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=receiver, tx_type=PointsTxType.SIGNUP_BONUS,
            amount=9, idempotency_key=f"seed:{receiver}",
        )
    r = await api.post(f"/items/{item_id}/request", headers=_auth(receiver))
    assert r.status_code == 200, r.text
    deal_id = r.json()["id"]
    assert (await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver))).status_code == 200
    assert (
        await api.post(f"/deals/{deal_id}/giver-confirm", headers=_auth(giver))
    ).status_code == 200
    settled = await deal_service.sweep_giver_confirmed_timeouts(sm, hours=0)
    assert any(v.deal_id == deal_id for v in settled)
    async with sm() as s:
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.settled_by == DealSettledBy.AUTO
        assert deal.settled_at is not None
    return deal_id, giver, receiver


async def _tx_sum(sm: async_sessionmaker, user_id: int, tx_type: PointsTxType) -> int:
    async with sm() as s:
        v = await s.scalar(
            select(func.coalesce(func.sum(PT.amount), 0)).where(
                PT.user_id == user_id, PT.type == tx_type
            )
        )
        return int(v or 0)


async def test_post_dispute_fraud_confirmed_full_flow(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    deal_id, giver, receiver = await _auto_settled_deal(api, sm, tag="59010")

    # Список сделок получателя: сервер сам говорит, что кнопка доступна.
    lst = await api.get("/deals?status_filter=all", headers=_auth(receiver))
    row = next(d for d in lst.json() if d["id"] == deal_id)
    assert row["settled_by"] == "AUTO" and row["post_dispute_available"] is True

    r = await api.post(
        f"/deals/{deal_id}/post-dispute",
        json={"reason": "Мы не встречались, вещь я не получала."},
        headers=_auth(receiver),
    )
    assert r.status_code == 200 and r.json()["post_dispute_opened_at"] is not None
    assert r.json()["post_dispute_available"] is False  # кнопка гаснет сразу
    # Идемпотентный повтор до вердикта.
    r2 = await api.post(
        f"/deals/{deal_id}/post-dispute",
        json={"reason": "Дубль — не должен ничего менять, идемпотентно."},
        headers=_auth(receiver),
    )
    assert r2.status_code == 200

    mod = await _user(sm, "+79995901099", moderator=True)
    r = await api.post(
        f"/admin/deals/{deal_id}/post-dispute/resolve?outcome=FRAUD_CONFIRMED",
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["post_dispute_outcome"] == "FRAUD_CONFIRMED"

    # Деньги: DEBIT обманщику −PRICE (баланс был ровно PRICE от кредита), RELEASE получателю +PRICE.
    assert await _tx_sum(sm, giver, PointsTxType.DEBIT) == -PRICE
    assert await _tx_sum(sm, receiver, PointsTxType.RELEASE) == PRICE
    async with sm() as s:
        assert await get_balance(s, giver) == 0
        assert await get_balance(s, receiver) == 9  # холд возвращён поверх остатка бонуса
        g = await s.get(User, giver)
        assert g is not None and g.rating_penalty > 0 and g.banned_until is not None
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status.value == "COMPLETED"  # статус не переписывается
        item = await s.get(Item, deal.item_id)
        assert item is not None and item.status == ItemStatus.HANDED_OVER
        # D-59: фрод выпал из completed-числителя trust-профиля обманщика.
        assert await rating_service.count_completed_deals(s, user_id=giver) == 0

    # Идемпотентный replay вердикта: второй DEBIT не появляется.
    r = await api.post(
        f"/admin/deals/{deal_id}/post-dispute/resolve?outcome=FRAUD_CONFIRMED",
        headers=_auth(mod),
    )
    assert r.status_code == 200
    assert await _tx_sum(sm, giver, PointsTxType.DEBIT) == -PRICE


async def test_post_dispute_rejected_moves_no_money_and_is_one_shot(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    deal_id, giver, receiver = await _auto_settled_deal(api, sm, tag="59020")
    assert (
        await api.post(
            f"/deals/{deal_id}/post-dispute",
            json={"reason": "Вещь не получена, продавец не пришёл."},
            headers=_auth(receiver),
        )
    ).status_code == 200
    mod = await _user(sm, "+79995902099", moderator=True)
    r = await api.post(
        f"/admin/deals/{deal_id}/post-dispute/resolve?outcome=REJECTED", headers=_auth(mod)
    )
    assert r.status_code == 200 and r.json()["post_dispute_outcome"] == "REJECTED"
    assert await _tx_sum(sm, giver, PointsTxType.DEBIT) == 0
    assert await _tx_sum(sm, receiver, PointsTxType.RELEASE) == 0
    async with sm() as s:
        g = await s.get(User, giver)
        assert g is not None and g.rating_penalty == 0 and g.banned_until is None
        # Отклонённый фрод НЕ выкидывает сделку из completed.
        assert await rating_service.count_completed_deals(s, user_id=giver) == 1
    # One-shot: после вердикта повтор → 409 (без релитигации).
    r = await api.post(
        f"/deals/{deal_id}/post-dispute",
        json={"reason": "Попытка пересудить уже отклонённый спор."},
        headers=_auth(receiver),
    )
    assert r.status_code == 409 and r.json()["error"] == "post_dispute_resolved"


async def test_post_dispute_gates(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    """RECEIVER-закрытая сделка и истёкшее окно — оба 409; короткая причина — 422."""
    # Обычное «Я забрала» → settled_by=RECEIVER → пост-спор недоступен.
    giver = await _user(sm, "+79995903001")
    receiver = await _user(sm, "+79995903002")
    async with sm() as s, s.begin():
        c = Category(key="DRESSES_59030", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        it = Item(
            owner_id=giver, category_id=c.id, photos=["items/x.jpg"], title="Платье",
            status=ItemStatus.ACTIVE, condition=ItemCondition.GOOD,
            price_points=PRICE, district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item_id = it.id
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=receiver, tx_type=PointsTxType.SIGNUP_BONUS,
            amount=9, idempotency_key=f"seed:{receiver}",
        )
    deal_id = (await api.post(f"/items/{item_id}/request", headers=_auth(receiver))).json()["id"]
    await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver))
    await api.post(f"/deals/{deal_id}/giver-confirm", headers=_auth(giver))
    await api.post(f"/deals/{deal_id}/receiver-confirm", headers=_auth(receiver))
    r = await api.post(
        f"/deals/{deal_id}/post-dispute",
        json={"reason": "Я сама подтвердила, но передумала."},
        headers=_auth(receiver),
    )
    assert r.status_code == 409 and r.json()["error"] == "post_dispute_unavailable"

    # Авто-закрытая, но окно истекло.
    deal_id2, _giver2, receiver2 = await _auto_settled_deal(api, sm, tag="59040")
    async with sm() as s, s.begin():
        deal = await s.get(Deal, deal_id2)
        assert deal is not None
        deal.settled_at = datetime.now(UTC) - timedelta(hours=100)
    r = await api.post(
        f"/deals/{deal_id2}/post-dispute",
        json={"reason": "Слишком поздно вспомнила про сделку."},
        headers=_auth(receiver2),
    )
    assert r.status_code == 409 and r.json()["error"] == "post_dispute_window_closed"

    # Причина короче минимума → 422 (условие PM: спор без содержания не принимается).
    deal_id3, _g3, receiver3 = await _auto_settled_deal(api, sm, tag="59050")
    r = await api.post(
        f"/deals/{deal_id3}/post-dispute", json={"reason": "нет"}, headers=_auth(receiver3)
    )
    assert r.status_code == 422


async def test_post_dispute_admin_queue_filter(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """GET /admin/deals?post_disputed=true — ЕДИНСТВЕННЫЙ путь модератора к пост-спорам (CRM-таб):
    открытый виден, после вердикта уходит, обычный DISPUTED-спор не подмешивается (QA-gate)."""
    deal_id, _giver, receiver = await _auto_settled_deal(api, sm, tag="59070")
    mod = await _user(sm, "+79995907099", moderator=True)

    # До открытия пост-спора очередь эту сделку не содержит.
    r = await api.get("/admin/deals?post_disputed=true", headers=_auth(mod))
    assert r.status_code == 200
    assert all(d["deal_id"] != deal_id for d in r.json())

    # Параллельно живёт обычный DISPUTED-спор — он принадлежит другой очереди.
    giver2 = await _user(sm, "+79995907101")
    receiver2 = await _user(sm, "+79995907102")
    async with sm() as s, s.begin():
        c = Category(key="DRESSES_59071", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        it = Item(
            owner_id=giver2, category_id=c.id, photos=["items/x.jpg"], title="Платье",
            status=ItemStatus.ACTIVE, condition=ItemCondition.GOOD,
            price_points=PRICE, district="Хамовники",
        )
        s.add(it)
        await s.flush()
        item2 = it.id
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=receiver2, tx_type=PointsTxType.SIGNUP_BONUS,
            amount=9, idempotency_key=f"seed:{receiver2}",
        )
    deal_id2 = (await api.post(f"/items/{item2}/request", headers=_auth(receiver2))).json()["id"]
    assert (await api.post(f"/deals/{deal_id2}/accept", headers=_auth(giver2))).status_code == 200
    disputed = await api.post(f"/deals/{deal_id2}/dispute", headers=_auth(receiver2))
    assert disputed.status_code == 200

    assert (
        await api.post(
            f"/deals/{deal_id}/post-dispute",
            json={"reason": "Мы так и не встретились, вещи у меня нет."},
            headers=_auth(receiver),
        )
    ).status_code == 200
    rows = (await api.get("/admin/deals?post_disputed=true", headers=_auth(mod))).json()
    ids = [d["deal_id"] for d in rows]
    assert deal_id in ids and deal_id2 not in ids  # DISPUTED не течёт в пост-очередь
    row = next(d for d in rows if d["deal_id"] == deal_id)
    assert row["post_dispute_opened_at"] is not None

    # После вердикта очередь пустеет (а DISPUTED-очередь по умолчанию свою сделку видит).
    assert (
        await api.post(
            f"/admin/deals/{deal_id}/post-dispute/resolve?outcome=REJECTED", headers=_auth(mod)
        )
    ).status_code == 200
    rows = (await api.get("/admin/deals?post_disputed=true", headers=_auth(mod))).json()
    assert all(d["deal_id"] != deal_id for d in rows)
    default_ids = [d["deal_id"] for d in (await api.get("/admin/deals", headers=_auth(mod))).json()]
    assert deal_id2 in default_ids


async def test_post_dispute_debit_floors_at_zero(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Обманщик уже потратил кредит → взыскание ограничено балансом (журнал не уходит в минус),
    возврат получателю при этом ПОЛНЫЙ (независимая ветка, D-19 mint/burn decoupling)."""
    deal_id, giver, receiver = await _auto_settled_deal(api, sm, tag="59060")
    async with atomic(sm) as s:
        await apply_ledger_entry(  # гивер «потратил» кредит (HOLD на другую вещь)
            s, user_id=giver, tx_type=PointsTxType.HOLD,
            amount=-PRICE, idempotency_key=f"spent:{giver}",
        )
    assert (
        await api.post(
            f"/deals/{deal_id}/post-dispute",
            json={"reason": "Встречи не было, вещи нет, кредит потрачен."},
            headers=_auth(receiver),
        )
    ).status_code == 200
    mod = await _user(sm, "+79995906099", moderator=True)
    r = await api.post(
        f"/admin/deals/{deal_id}/post-dispute/resolve?outcome=FRAUD_CONFIRMED", headers=_auth(mod)
    )
    assert r.status_code == 200
    assert await _tx_sum(sm, giver, PointsTxType.DEBIT) == 0  # пол на нуле: списывать нечего
    assert await _tx_sum(sm, receiver, PointsTxType.RELEASE) == PRICE  # возврат всё равно полный
    async with sm() as s:
        assert await get_balance(s, giver) == 0
