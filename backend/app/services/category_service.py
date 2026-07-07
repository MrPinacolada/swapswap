"""Category catalogue (D-02/D-44) — wardrobe only, base ×3 scale. Final item price =
round(base × condition_factor) computed at publish (Sprint 2).

D-44: categories are ATOMIC (Джинсы, Юбки, Куртки…) bucketed into ~10 type-GROUPS. The user picks
an atomic category (sets the price); the neuromoderator classifies the photo to a GROUP, so
category-mismatch is judged at group granularity (see moderation._TAXONOMY = these group keys).
"""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category

# Type-groups, in picker order. `key` is the group slug the moderator classifies to (mismatch is
# compared at THIS level, not the atomic one); `name` is the RU section header in the picker.
CATEGORY_GROUPS: list[dict[str, str]] = [
    {"key": "TOPS", "name": "Верх"},
    {"key": "BOTTOMS", "name": "Низ"},
    {"key": "DRESSES", "name": "Платья"},
    {"key": "OUTERWEAR", "name": "Верхняя одежда"},
    {"key": "FOOTWEAR", "name": "Обувь"},
    {"key": "BAGS", "name": "Сумки"},
    {"key": "ACCESSORIES", "name": "Аксессуары"},
    {"key": "UNDERWEAR_HOME", "name": "Бельё и домашнее"},
    {"key": "SWIMWEAR", "name": "Пляжное"},
    {"key": "KIDS", "name": "Детское"},
]

# Atomic categories per group: (atomic key, RU name, base_price_points on the ×3 grid).
# Names use concrete garment nouns (ux gate: «Верх»/«Верхняя одежда» were confusable homonyms).
_ATOMICS: dict[str, list[tuple[str, str, int]]] = {
    "TOPS": [
        ("TOPS_TSHIRTS", "Футболки и майки", 6),
        ("TOPS_SHIRTS", "Рубашки и блузки", 6),
        ("TOPS_SWEATERS", "Свитеры и кофты", 6),
        ("TOPS_HOODIES", "Худи и свитшоты", 6),
        ("TOPS_TOPS", "Топы", 6),
    ],
    "BOTTOMS": [
        ("BOTTOMS_JEANS", "Джинсы", 6),
        ("BOTTOMS_PANTS", "Брюки", 6),
        ("BOTTOMS_SKIRTS", "Юбки", 6),
        ("BOTTOMS_SHORTS", "Шорты", 6),
        ("BOTTOMS_LEGGINGS", "Легинсы", 6),
    ],
    "DRESSES": [
        ("DRESSES_DRESSES", "Платья", 9),
        ("DRESSES_JUMPSUITS", "Комбинезоны", 9),
        ("DRESSES_SUNDRESSES", "Сарафаны", 9),
    ],
    "OUTERWEAR": [
        ("OUTERWEAR_JACKETS", "Куртки", 12),
        ("OUTERWEAR_COATS", "Пальто", 12),
        ("OUTERWEAR_PUFFERS", "Пуховики и парки", 12),
        ("OUTERWEAR_RAINCOATS", "Плащи и ветровки", 12),
        ("OUTERWEAR_VESTS", "Жилеты", 9),
    ],
    "FOOTWEAR": [
        ("FOOTWEAR_SNEAKERS", "Кроссовки и кеды", 9),
        ("FOOTWEAR_BOOTS", "Ботинки и сапоги", 9),
        ("FOOTWEAR_SHOES", "Туфли", 9),
        ("FOOTWEAR_SANDALS", "Босоножки", 9),
        ("FOOTWEAR_HOME", "Домашняя обувь", 3),
    ],
    "BAGS": [
        ("BAGS_BAGS", "Сумки", 9),
        ("BAGS_BACKPACKS", "Рюкзаки", 9),
        ("BAGS_CLUTCHES", "Клатчи и кошельки", 6),
    ],
    "ACCESSORIES": [
        ("ACC_HATS", "Шапки", 3),
        ("ACC_SCARVES", "Шарфы и платки", 3),
        ("ACC_GLOVES", "Перчатки", 3),
        ("ACC_BELTS", "Ремни", 3),
        ("ACC_GLASSES", "Очки", 3),
        ("ACC_JEWELRY", "Украшения", 3),
    ],
    "UNDERWEAR_HOME": [
        ("UNDER_UNDERWEAR", "Бельё", 3),
        ("UNDER_SLEEPWEAR", "Пижамы и халаты", 3),
        ("UNDER_SOCKS", "Носки и колготки", 3),
    ],
    "SWIMWEAR": [
        ("SWIM_SWIMSUITS", "Купальники", 6),
        ("SWIM_BEACHWEAR", "Пляжная одежда", 6),
    ],
    "KIDS": [
        ("KIDS_CLOTHING", "Детская одежда", 6),
        ("KIDS_OUTERWEAR", "Детская верхняя одежда", 6),
        ("KIDS_FOOTWEAR", "Детская обувь", 6),
        ("KIDS_ACCESSORIES", "Детские аксессуары", 3),
    ],
}


def _build_seed() -> list[dict[str, object]]:
    """Flatten groups→atomics into the seed rows, stamping a global picker sort_order."""
    seed: list[dict[str, object]] = []
    order = 0
    for group in CATEGORY_GROUPS:
        for key, name, base in _ATOMICS[group["key"]]:
            seed.append(
                {
                    "key": key,
                    "name": name,
                    "group_key": group["key"],
                    "base_price_points": base,
                    "sort_order": order,
                }
            )
            order += 1
    return seed


CATEGORY_SEED: list[dict[str, object]] = _build_seed()

# Distinct group slugs, in order — the moderator's classification target (D-44).
CATEGORY_GROUP_KEYS: list[str] = [g["key"] for g in CATEGORY_GROUPS]

# D-02: bases stay on the ×3 scale {3,6,9,12}. Soft guard against a typo (e.g. 10 for 9) that would
# break the pricing intuition + the 9-point signup bonus (D-01). Not a DB CHECK — owner tuning by
# telemetry stays open (BA gate FR-5.2).
if not all(
    isinstance(c["base_price_points"], int) and c["base_price_points"] % 3 == 0
    for c in CATEGORY_SEED
):
    raise ValueError("Category base_price_points must stay on the ×3 scale (D-02)")


async def seed_categories(session: AsyncSession) -> int:
    """Idempotent upsert of the catalogue (re-running updates name/price/group/order by key).
    Does NOT remove retired keys — that's a one-time data migration (D-44 backfill)."""
    stmt = pg_insert(Category).values(CATEGORY_SEED)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "name": stmt.excluded.name,
            "base_price_points": stmt.excluded.base_price_points,
            "group_key": stmt.excluded.group_key,
            "sort_order": stmt.excluded.sort_order,
        },
    )
    await session.execute(stmt)
    return len(CATEGORY_SEED)
