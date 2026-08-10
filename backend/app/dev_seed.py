"""Dev-only seed for the simulator loop: a login user (+79990000777) in Москва, a neighbour
with 100 ACTIVE items (real Unsplash photos) for the feed, own items in mixed statuses for
MyItems, and a generous point balance. Run: `uv run python -m app.dev_seed`. NOT for production."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionFactory
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.services.category_service import seed_categories
from app.services.points_service import apply_ledger_entry, grant_signup_bonus
from app.services.pricing import compute_price_points

ME = "+79990000777"
NEIGHBOUR = "+79990000888"
CITY = "Москва"  # city-level geo (D-17)

FEED_COUNT = 100
SEED_POINTS = 300  # dev convenience: enough to right-swipe freely while testing the deck


def _photo(photo_id: str) -> str:
    return f"https://images.unsplash.com/{photo_id}?w=900&h=1200&fit=crop&crop=entropy&q=80&auto=format"


# 24 coherent (title, category, photo) combos — photo roughly matches the title (read off a
# contact sheet of the pool). Cycled across the 100 items → varied + on-theme.
ITEMS = [
    ("Джинсовая рубашка", "TOPS_SHIRTS", "photo-1539533113208-f6df8cc8b543"),
    ("Шерстяное пальто", "OUTERWEAR_COATS", "photo-1611312449408-fcece27cdbb7"),
    ("Летнее платье", "DRESSES_DRESSES", "photo-1496747611176-843222e1e57c"),
    ("Кожаная сумка", "BAGS_BAGS", "photo-1584917865442-de89df76afd3"),
    ("Вязаный свитер", "TOPS_SWEATERS", "photo-1576566588028-4147f3842f27"),
    ("Белая футболка", "TOPS_TSHIRTS", "photo-1521572163474-6864f9cf17ab"),
    ("Кроссовки красные", "FOOTWEAR_SNEAKERS", "photo-1542291026-7eec264c27ff"),
    ("Кардиган кремовый", "TOPS_SWEATERS", "photo-1434389677669-e08b4cac3105"),
    ("Пальто оверсайз", "OUTERWEAR_COATS", "photo-1485462537746-965f33f7f6a7"),
    ("Рубашка в клетку", "TOPS_SHIRTS", "photo-1490481651871-ab68de25d43d"),
    ("Туфли на каблуке", "FOOTWEAR_SHOES", "photo-1525507119028-ed4c629a60a3"),
    ("Чёрное платье", "DRESSES_DRESSES", "photo-1551028719-00167b16eac5"),
    ("Платье миди", "DRESSES_DRESSES", "photo-1503342217505-b0a15ec3261c"),
    ("Рубашка мужская", "TOPS_SHIRTS", "photo-1487222477894-8943e31ef7b2"),
    ("Белая рубашка", "TOPS_SHIRTS", "photo-1620799140408-edc6dcb6d633"),
    ("Розовый свитер", "TOPS_SWEATERS", "photo-1556905055-8f358a7a47b2"),
    ("Тёплый шарф", "ACC_SCARVES", "photo-1581044777550-4cfa60707c03"),
    ("Футболка с принтом", "TOPS_TSHIRTS", "photo-1554568218-0f1715e72254"),
    ("Сумка через плечо", "BAGS_BAGS", "photo-1591047139829-d91aecb6caea"),
    ("Джинсы прямые", "BOTTOMS_JEANS", "photo-1602293589930-45aad59ba3ab"),
    ("Серая футболка", "TOPS_TSHIRTS", "photo-1564584217132-2271feaeb3c5"),
    ("Худи оверсайз", "TOPS_HOODIES", "photo-1542272604-787c3835535d"),
    ("Кофта на молнии", "TOPS_SWEATERS", "photo-1551489186-cf8726f514f8"),
    ("Кроссовки белые", "FOOTWEAR_SNEAKERS", "photo-1560769629-975ec94e6a86"),
]
CONDITIONS = [ItemCondition.NEW, ItemCondition.GOOD, ItemCondition.FAIR]


async def _user(session: AsyncSession, phone: str, district: str) -> User:
    await session.execute(
        pg_insert(User)
        .values(phone=phone, district=district)
        .on_conflict_do_nothing(index_elements=["phone"])
    )
    user = await session.scalar(select(User).where(User.phone == phone))
    if user is None:  # unreachable after the upsert, but keeps ruff/mypy honest (no assert)
        raise RuntimeError(f"dev seed: user {phone} not found after upsert")
    # keep geo in sync on re-runs (e.g. after the district→city switch)
    user.district = district
    return user


async def main() -> None:
    async with SessionFactory() as session, session.begin():
        await seed_categories(session)
        cats = {c.key: c for c in (await session.scalars(select(Category))).all()}
        me = await _user(session, ME, CITY)
        neighbour = await _user(session, NEIGHBOUR, CITY)

        # fresh swipe/points state + items each run
        uids = [me.id, neighbour.id]
        await session.execute(delete(Favorite).where(Favorite.user_id.in_(uids)))
        await session.execute(delete(Deal).where(Deal.receiver_id.in_(uids)))
        await session.execute(delete(SwipeLeft).where(SwipeLeft.user_id.in_(uids)))
        await session.execute(delete(PointsTransaction).where(PointsTransaction.user_id.in_(uids)))
        await session.execute(delete(Item).where(Item.owner_id.in_(uids)))

        # 100 ACTIVE feed items owned by the neighbour, all in the login user's city.
        for i in range(FEED_COUNT):
            title, key, photo_id = ITEMS[i % len(ITEMS)]
            cat = cats[key]
            condition = CONDITIONS[i % len(CONDITIONS)]
            session.add(
                Item(
                    owner_id=neighbour.id,
                    category_id=cat.id,
                    condition=condition,
                    price_points=compute_price_points(cat.base_price_points, condition),
                    photos=[_photo(photo_id)],
                    title=title,
                    status=ItemStatus.ACTIVE,
                    district=CITY,
                )
            )

        # own items in mixed statuses for the MyItems screen (D-44: atomic category keys)
        tops = cats["TOPS_SWEATERS"]
        session.add(
            Item(
                owner_id=me.id,
                category_id=tops.id,
                condition=ItemCondition.GOOD,
                price_points=compute_price_points(tops.base_price_points, ItemCondition.GOOD),
                photos=[_photo("photo-1576566588028-4147f3842f27")],
                title="Вязаный свитер",
                status=ItemStatus.ACTIVE,
                district=CITY,
            )
        )
        session.add(
            Item(
                owner_id=me.id,
                category_id=tops.id,
                photos=[_photo("photo-1521572163474-6864f9cf17ab")],
                title="Белая футболка",
                status=ItemStatus.PENDING,
                district=CITY,
            )
        )
        session.add(
            Item(
                owner_id=me.id,
                category_id=cats["FOOTWEAR_SNEAKERS"].id,
                photos=[_photo("photo-1542291026-7eec264c27ff")],
                title="Кроссовки, 38",
                status=ItemStatus.REJECTED,
                rejected_reason="Фото не показывает вещь. Попробуй снять при хорошем освещении.",
                district=CITY,
            )
        )
        await grant_signup_bonus(session, me.id, SEED_POINTS)

        # A live deal so the deal-gated delight is visible: warm milestones (#38/#39/#32) + the
        # held-points reserve (#16). me is the RECEIVER and the giver has already confirmed, so it
        # sits at GIVER_CONFIRMED with «Я забрала» armed. A HOLD keyed to the deal freezes the
        # receiver's points (D-18) → the profile shows the 🔒 reserve; the giver has a NAME so the
        # action-bar leads read «Лена …».
        neighbour.name = "Лена"
        deal_cat = cats["DRESSES_DRESSES"]
        deal_price = compute_price_points(deal_cat.base_price_points, ItemCondition.NEW)
        deal_item = Item(
            owner_id=neighbour.id,
            category_id=deal_cat.id,
            condition=ItemCondition.NEW,
            price_points=deal_price,
            photos=[_photo("photo-1496747611176-843222e1e57c")],
            title="Летнее платье",
            status=ItemStatus.RESERVED,  # in a deal → out of the feed
            district=CITY,
        )
        session.add(deal_item)
        await session.flush()
        now = datetime.now(UTC)
        deal = Deal(
            item_id=deal_item.id,
            giver_id=neighbour.id,
            receiver_id=me.id,
            status=DealStatus.GIVER_CONFIRMED,
            accepted_at=now - timedelta(hours=2),
            giver_confirmed_at=now - timedelta(minutes=15),
        )
        session.add(deal)
        await session.flush()
        await apply_ledger_entry(
            session,
            user_id=me.id,
            tx_type=PointsTxType.HOLD,
            amount=-deal_price,
            idempotency_key=f"seed-hold:{me.id}",
            related_item_id=deal_item.id,
            related_deal_id=deal.id,
        )
        session.add_all(
            [
                ChatMessage(
                    deal_id=deal.id, sender_id=neighbour.id, text="Привет! Заберёшь сегодня?"
                ),
                ChatMessage(deal_id=deal.id, sender_id=me.id, text="Да, ближе к вечеру подойду"),
            ]
        )
    print(  # noqa: T201
        f"dev seed: {FEED_COUNT} feed items + 3 own + {SEED_POINTS} pts + 1 live deal "
        f"(GIVER_CONFIRMED, hold {deal_price}) ({CITY})"
    )


if __name__ == "__main__":
    asyncio.run(main())
