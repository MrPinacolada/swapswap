"""Разовый добор бэклога B-85 (`app/scripts/close_orphan_items.py`): безопасные вещи ушедших
владельцев закрываются тем же способом, что и при удалении аккаунта; вещи с ЖИВОЙ сделкой не
трогаются вовсе и перечисляются владельцу — там висят замороженные баллы, а журнал append-only
(D-07). Повторный прогон ничего не меняет."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.user import User
from app.scripts.close_orphan_items import run
from app.services import points_service
from app.services.account_service import OWNER_DELETED_REASON


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, deleted: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники")
        if deleted:
            u.deleted_at = datetime.now(UTC)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS", name="Верх", base_price_points=6, group_key="TOPS")
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    *,
    status: ItemStatus = ItemStatus.ACTIVE,
    geo_pinned: bool = False,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Платье",
            status=status,
            price_points=7,
            district="Хамовники",
        )
        if geo_pinned:
            it.geo_pinned = True
            it.lat, it.lon = 55.73, 37.59
        s.add(it)
        await s.flush()
        return it.id


async def _held_deal(
    sm: async_sessionmaker[AsyncSession], *, item_id: int, giver: int, receiver: int
) -> int:
    """Сделка в AGREED с настоящим HOLD в журнале — ровно то состояние, из-за которого вещь
    попадает в опасное ведро (баллы получателя заморожены и обязаны разморозиться штатно)."""
    async with sm() as s, s.begin():
        deal = Deal(
            item_id=item_id,
            giver_id=giver,
            receiver_id=receiver,
            status=DealStatus.AGREED,
            accepted_at=datetime.now(UTC),
        )
        s.add(deal)
        await s.flush()
        deal_id = deal.id
    async with points_service.atomic(sm) as s:
        await points_service.grant_signup_bonus(s, receiver, 9)
    async with points_service.atomic(sm) as s:
        await points_service.apply_ledger_entry(
            s,
            user_id=receiver,
            tx_type=PointsTxType.HOLD,
            amount=-7,
            idempotency_key=f"hold:{deal_id}",
            related_item_id=item_id,
            related_deal_id=deal_id,
        )
    return deal_id


async def test_closes_safe_items_leaves_risky_and_is_idempotent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    ghost = await _user(sm, "+79990850001", deleted=True)
    alive = await _user(sm, "+79990850002")
    receiver = await _user(sm, "+79990850003")
    cid = await _category(sm)

    safe_a = await _item(sm, ghost, cid)
    safe_b = await _item(sm, ghost, cid, geo_pinned=True)
    risky = await _item(sm, ghost, cid, status=ItemStatus.RESERVED)
    alive_item = await _item(sm, alive, cid)
    already_closed = await _item(sm, ghost, cid, status=ItemStatus.WITHDRAWN)
    deal_id = await _held_deal(sm, item_id=risky, giver=ghost, receiver=receiver)

    summary = await run(sm)
    assert summary.candidates == 3  # WITHDRAWN терминален и в бэклог не входит
    assert summary.safe == 2 and summary.closed == 2
    assert summary.geo_unpinned == 1

    async with sm() as s:
        rows = {i.id: i for i in (await s.scalars(select(Item).order_by(Item.id))).all()}
    # Безопасные закрыты ТЕМ ЖЕ способом, что и при удалении аккаунта: статус, причина, якорь
    # ретеншна (без `terminal_at` фото такой вещи не забрал бы `purge_item_photos`, D-32).
    for iid in (safe_a, safe_b):
        assert rows[iid].status == ItemStatus.REJECTED
        assert rows[iid].rejected_reason == OWNER_DELETED_REASON
        assert rows[iid].terminal_at is not None
    assert rows[safe_b].lat is None and rows[safe_b].geo_pinned is False
    # Опасная не тронута ничем — ни статусом, ни точкой.
    assert rows[risky].status == ItemStatus.RESERVED and rows[risky].rejected_reason is None
    # Живой владелец и уже закрытая вещь не задеты.
    assert rows[alive_item].status == ItemStatus.ACTIVE
    assert rows[already_closed].status == ItemStatus.WITHDRAWN

    # Опасная перечислена с деталями, по которым владелец примет решение руками.
    assert len(summary.risky) == 1
    r = summary.risky[0]
    assert r.item_id == risky and r.deal_id == deal_id
    assert r.deal_status == DealStatus.AGREED and r.receiver_id == receiver
    assert r.held_points == 7  # реально замороженные баллы, а не цена из карточки

    # Журнал не тронут: скрипт не пишет в него ни строки.
    async with sm() as s:
        assert await points_service.get_balance(s, receiver) == 2  # 9 бонус − 7 холд

    # Повторный прогон: закрывать больше нечего, опасный список тот же.
    again = await run(sm)
    assert again.candidates == 1 and again.safe == 0 and again.closed == 0
    assert [x.item_id for x in again.risky] == [risky]


async def test_estimate_writes_nothing(sm: async_sessionmaker[AsyncSession]) -> None:
    ghost = await _user(sm, "+79990850010", deleted=True)
    cid = await _category(sm)
    item_id = await _item(sm, ghost, cid)

    summary = await run(sm, estimate=True)
    assert summary.candidates == 1 and summary.safe == 1
    assert summary.closed == 0 and summary.geo_unpinned == 0
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.ACTIVE


async def test_requested_deal_reports_committed_reserve(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """У REQUESTED холда ещё нет (D-18), но цена уже занята овер-коммит-гардом (D-97) — владелец
    должен видеть и это, иначе «заморожено 0» прочиталось бы как «можно закрывать»."""
    ghost = await _user(sm, "+79990850020", deleted=True)
    receiver = await _user(sm, "+79990850021")
    cid = await _category(sm)
    item_id = await _item(sm, ghost, cid, status=ItemStatus.PENDING_ACCEPTANCE)
    async with sm() as s, s.begin():
        s.add(
            Deal(
                item_id=item_id,
                giver_id=ghost,
                receiver_id=receiver,
                status=DealStatus.REQUESTED,
            )
        )

    summary = await run(sm)
    assert summary.closed == 0 and len(summary.risky) == 1
    r = summary.risky[0]
    assert r.held_points == 0 and r.committed_points == 7
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE


async def test_deal_born_between_scan_and_update_is_not_closed(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Гейт-прогон 2026-08-30: между классификацией и UPDATE не было ни замка, ни перепроверки.

    Окно реальное: вещь только что была ACTIVE и без сделки — значит она в ленте, и «Хочу
    забрать» проходит штатно. Скрипт закрыл бы её в REJECTED поверх живой заявки, то есть попал
    бы ровно в то опасное ведро, которое по своему же обещанию не трогает: у REQUESTED цена
    зарезервирована овер-коммит-гардом (D-97), у AGREED висит HOLD, а журнал append-only (D-07)
    — разморозить его штатным путём стало бы нечем.

    Гонку воспроизводим детерминированно: подменяем `_scan` так, чтобы он вернул id вещи как
    безопасный, а сделка появилась ПОСЛЕ него — ровно то, что делает живой пользователь.
    """
    from app.scripts import close_orphan_items as script

    gone = await _user(sm, "+79990555001", deleted=True)
    receiver = await _user(sm, "+79990555002")
    cid = await _category(sm)
    item_id = await _item(sm, gone, cid)
    orig_scan = script._scan  # noqa: SLF001 — тест про внутренний порядок шагов

    async def _racy_scan(session: AsyncSession):  # noqa: ANN202
        summary, safe_ids = await orig_scan(session)
        # ...и здесь, ПОСЛЕ классификации, приезжает живая заявка.
        session.add(
            Deal(
                item_id=item_id,
                giver_id=gone,
                receiver_id=receiver,
                status=DealStatus.REQUESTED,
            )
        )
        await session.flush()
        return summary, safe_ids

    script._scan = _racy_scan  # type: ignore[assignment]
    try:
        summary = await run(sm)
    finally:
        script._scan = orig_scan  # type: ignore[assignment]

    assert summary.safe == 1  # классификация всё ещё считает её безопасной...
    assert summary.closed == 0  # ...а UPDATE её уже не трогает
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status is ItemStatus.ACTIVE and item.rejected_reason is None
