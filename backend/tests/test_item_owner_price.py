"""D-150 (владелец 2026-09-24): отдающий снижает цену своей вещи числом.

Правила владельца: только вниз от цены по шкале D-02, минимум 1 балл («ноль нельзя»), только пока
вещь в ленте и на неё нет заявок. Баллы не создаются и не сгорают: сколько заморозит получатель,
столько получит отдающий — поэтому дальше по потоку сделки читается итоговая `price_points`.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.pricing import apply_prices

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Москва", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


async def _item(
    sm: SM,
    owner_id: int,
    *,
    status: ItemStatus = ItemStatus.ACTIVE,
    system: int | None = 9,
    price: int | None = 9,
    owner_price: int | None = None,
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=f"TOPS_{owner_id}", name="Верх", base_price_points=8)
        s.add(c)
        await s.flush()
        item = Item(
            owner_id=owner_id,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Пальто",
            status=status,
            condition=ItemCondition.GOOD,
            price_points=price,
            system_price_points=system,
            owner_price_points=owner_price,
            district="Москва",
            lat=55.7558,
            lon=37.6173,
        )
        s.add(item)
        await s.flush()
        return item.id


async def _get(sm: SM, item_id: int) -> Item:
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        return item


async def test_owner_lowers_price_to_any_number_down_to_one(api: httpx.AsyncClient, sm: SM) -> None:
    owner = await _user(sm, "+79995551501")
    iid = await _item(sm, owner)

    r = await api.patch(f"/items/{iid}/price", json={"price_points": 4}, headers=_auth(owner))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["price_points"], body["system_price_points"]) == (4, 9)
    item = await _get(sm, iid)
    assert (item.price_points, item.owner_price_points, item.system_price_points) == (4, 4, 9)

    r = await api.patch(f"/items/{iid}/price", json={"price_points": 1}, headers=_auth(owner))
    assert r.status_code == 200 and r.json()["price_points"] == 1

    # Вернуть шкалу — прислать системную цену: выбор отдающего забывается.
    r = await api.patch(f"/items/{iid}/price", json={"price_points": 9}, headers=_auth(owner))
    assert r.status_code == 200 and r.json()["price_points"] == 9
    item = await _get(sm, iid)
    assert item.owner_price_points is None

    async with sm() as s:
        events = list(
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "item_price_changed")
                .order_by(AnalyticsEvent.id)
            )
        )
    assert [(e.props or {}).get("price_after") for e in events] == [4, 1, 9]
    assert all(e.item_id == iid and "user_id" not in (e.props or {}) for e in events)


@pytest.mark.parametrize("value", [0, -3, 10, 100])
async def test_price_out_of_range_is_rejected(api: httpx.AsyncClient, sm: SM, value: int) -> None:
    """Ноль нельзя (владелец), отрицательное нельзя, выше шкалы D-02 нельзя."""
    owner = await _user(sm, f"+7999555152{abs(value) % 10}")
    iid = await _item(sm, owner)
    r = await api.patch(f"/items/{iid}/price", json={"price_points": value}, headers=_auth(owner))
    assert r.status_code == 422, r.text
    assert (await _get(sm, iid)).price_points == 9


@pytest.mark.parametrize(
    "status",
    [
        ItemStatus.PENDING,
        ItemStatus.PENDING_ACCEPTANCE,
        ItemStatus.RESERVED,
        ItemStatus.HANDED_OVER,
        ItemStatus.WITHDRAWN,
    ],
)
async def test_price_only_while_in_feed_without_requests(
    api: httpx.AsyncClient, sm: SM, status: ItemStatus
) -> None:
    """С «Хочу забрать» вещь уходит в PENDING_ACCEPTANCE; после принятия HOLD и CREDIT читают
    цену живьём — менять её посреди сделки нельзя."""
    owner = await _user(sm, f"+799955515{list(ItemStatus).index(status):02d}")
    iid = await _item(sm, owner, status=status)
    r = await api.patch(f"/items/{iid}/price", json={"price_points": 3}, headers=_auth(owner))
    assert r.status_code == 409 and r.json()["error"] == "price_locked"
    assert (await _get(sm, iid)).price_points == 9


async def test_someone_elses_item_is_404(api: httpx.AsyncClient, sm: SM) -> None:
    owner = await _user(sm, "+79995551531")
    other = await _user(sm, "+79995551532")
    iid = await _item(sm, owner)
    r = await api.patch(f"/items/{iid}/price", json={"price_points": 3}, headers=_auth(other))
    assert r.status_code == 404


async def test_legacy_item_without_system_price_uses_its_price_as_ceiling(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Вещи до миграции (или дев-сид) без `system_price_points`: потолок — текущая цена."""
    owner = await _user(sm, "+79995551533")
    iid = await _item(sm, owner, system=None, price=7)
    r = await api.patch(f"/items/{iid}/price", json={"price_points": 8}, headers=_auth(owner))
    assert r.status_code == 422
    r = await api.patch(f"/items/{iid}/price", json={"price_points": 5}, headers=_auth(owner))
    assert r.status_code == 200
    item = await _get(sm, iid)
    assert (item.price_points, item.system_price_points, item.owner_price_points) == (5, 7, 5)


def test_moderation_keeps_the_owner_choice_while_it_is_below_the_scale() -> None:
    """Модерация пересчитывает шкалу, но снижение отдающего переживает её, пока оно ниже шкалы;
    если шкала упала ниже выбора — действует шкала, и выбор забывается."""
    item = Item(owner_price_points=4)
    apply_prices(item, 9)
    assert (item.price_points, item.system_price_points, item.owner_price_points) == (4, 9, 4)
    apply_prices(item, 3)
    assert (item.price_points, item.system_price_points, item.owner_price_points) == (3, 3, None)
    fresh = Item()
    apply_prices(fresh, 7)
    assert (fresh.price_points, fresh.system_price_points, fresh.owner_price_points) == (7, 7, None)
