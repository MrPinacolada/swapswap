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
    # D-41: wardrobe-adjacent clothing TYPES (PM+BA gate). Not «быт» — that would be a D-02 scope
    # amendment. FORMAL_ACCESSORIES = 6 (on the ×3 grid; PM's 5 broke it) — elevated over everyday
    # ACCESSORIES (3), same apparel tier + cold-start posture as SPORTSWEAR/SWIMWEAR.
    {"key": "SPORTSWEAR", "name": "Спортивная одежда", "base_price_points": 6},
    {"key": "NIGHTWEAR", "name": "Бельё и ночная одежда", "base_price_points": 3},
    {"key": "SWIMWEAR", "name": "Купальники и пляжная одежда", "base_price_points": 6},
    {"key": "FORMAL_ACCESSORIES", "name": "Аксессуары для праздников", "base_price_points": 6},
]

# D-02: bases stay on the ×3 scale {3,6,9,12}. Soft guard against a typo (e.g. 10 for 9) that would
# break the pricing intuition + the 9-point signup bonus (D-01). Not a DB CHECK — owner tuning by
# telemetry stays open (BA gate FR-5.2).
if not all(
    isinstance(c["base_price_points"], int) and c["base_price_points"] % 3 == 0
    for c in CATEGORY_SEED
):
    raise ValueError("Category base_price_points must stay on the ×3 scale (D-02)")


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
