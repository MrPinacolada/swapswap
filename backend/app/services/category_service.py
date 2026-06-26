"""Category catalogue (D-02) — wardrobe only, base ×3 scale. Final item price =
round(base × condition_factor) is computed at publish (Sprint 2)."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category

CATEGORY_SEED: list[dict[str, object]] = [
    {"key": "ACCESSORIES", "name": "Аксессуары", "base_price_points": 3},
    {"key": "TOPS_BOTTOMS", "name": "Верх и низ", "base_price_points": 6},
    {"key": "KIDSWEAR", "name": "Детское", "base_price_points": 6},
    {"key": "DRESSES", "name": "Платья", "base_price_points": 9},
    {"key": "FOOTWEAR", "name": "Обувь", "base_price_points": 9},
    {"key": "BAGS", "name": "Сумки", "base_price_points": 9},
    {"key": "OUTERWEAR", "name": "Верхняя одежда", "base_price_points": 12},
]


async def seed_categories(session: AsyncSession) -> int:
    """Idempotent upsert of the catalogue (re-running updates names/prices). Returns count."""
    stmt = pg_insert(Category).values(CATEGORY_SEED)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "name": stmt.excluded.name,
            "base_price_points": stmt.excluded.base_price_points,
        },
    )
    await session.execute(stmt)
    return len(CATEGORY_SEED)
