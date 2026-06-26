"""Dev-only seed for the simulator loop: a login user (+79990000777), a neighbour with
ACTIVE items (real Unsplash photos) for the feed, and own items in mixed statuses for
MyItems. Run: `uv run python -m app.dev_seed`. NOT for production."""

from __future__ import annotations

import asyncio

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionFactory
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.category_service import seed_categories
from app.services.pricing import compute_price_points

ME = "+79990000777"
NEIGHBOUR = "+79990000888"


def _photo(photo_id: str) -> str:
    return f"https://images.unsplash.com/{photo_id}?w=900&h=1200&fit=crop&crop=entropy&q=80&auto=format"


# (title, category key, condition, district, unsplash id)
FEED_ITEMS = [
    ("Шерстяное пальто", "OUTERWEAR", ItemCondition.NEW, "Хамовники", "photo-1539533113208-f6df8cc8b543"),
    ("Джинсовая куртка", "TOPS_BOTTOMS", ItemCondition.GOOD, "Хамовники", "photo-1611312449408-fcece27cdbb7"),
    ("Летнее платье", "DRESSES", ItemCondition.GOOD, "Тверской", "photo-1496747611176-843222e1e57c"),
    ("Кожаная сумка", "BAGS", ItemCondition.FAIR, "Хамовники", "photo-1584917865442-de89df76afd3"),
]


async def _user(session: AsyncSession, phone: str, district: str) -> User:
    await session.execute(
        pg_insert(User).values(phone=phone, district=district).on_conflict_do_nothing(
            index_elements=["phone"]
        )
    )
    user = await session.scalar(select(User).where(User.phone == phone))
    if user is None:  # unreachable after the upsert, but keeps ruff/mypy honest (no assert)
        raise RuntimeError(f"dev seed: user {phone} not found after upsert")
    return user


async def main() -> None:
    async with SessionFactory() as session, session.begin():
        await seed_categories(session)
        cats = {c.key: c for c in (await session.scalars(select(Category))).all()}
        me = await _user(session, ME, "Хамовники")
        neighbour = await _user(session, NEIGHBOUR, "Хамовники")

        # fresh items each run
        await session.execute(delete(Item).where(Item.owner_id.in_([me.id, neighbour.id])))

        for title, key, condition, district, photo_id in FEED_ITEMS:
            cat = cats[key]
            session.add(
                Item(
                    owner_id=neighbour.id,
                    category_id=cat.id,
                    condition=condition,
                    price_points=compute_price_points(cat.base_price_points, condition),
                    photos=[_photo(photo_id)],
                    title=title,
                    status=ItemStatus.ACTIVE,
                    district=district,
                )
            )

        tops = cats["TOPS_BOTTOMS"]
        session.add(
            Item(
                owner_id=me.id,
                category_id=tops.id,
                condition=ItemCondition.GOOD,
                price_points=compute_price_points(tops.base_price_points, ItemCondition.GOOD),
                photos=[_photo("photo-1576566588028-4147f3842f27")],
                title="Вязаный свитер",
                status=ItemStatus.ACTIVE,
                district="Хамовники",
            )
        )
        session.add(
            Item(
                owner_id=me.id,
                category_id=tops.id,
                photos=[_photo("photo-1521572163474-6864f9cf17ab")],
                title="Белая футболка",
                status=ItemStatus.PENDING,
                district="Хамовники",
            )
        )
        session.add(
            Item(
                owner_id=me.id,
                category_id=cats["FOOTWEAR"].id,
                photos=[_photo("photo-1542291026-7eec264c27ff")],
                title="Кроссовки, 38",
                status=ItemStatus.REJECTED,
                rejected_reason="Фото не показывает вещь. Попробуй снять при хорошем освещении.",
                district="Хамовники",
            )
        )
    print("dev seed: 4 feed items + 3 own items")  # noqa: T201


if __name__ == "__main__":
    asyncio.run(main())
