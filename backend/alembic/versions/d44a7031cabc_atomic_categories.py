"""D-44: atomic categories + type-groups; remap items off the old 11 broad categories.

Adds `categories.group_key` + `sort_order`, inserts the 41 atomic categories, remaps every existing
`items.category_id` from the retired broad keys to a new atomic (TOPS_BOTTOMS / SPORTSWEAR split by
title keyword — best-effort, zero economic impact: only `category_id` moves, published
`price_points` snapshots are untouched, D-02/D-07), then deletes the retired keys.

Revision ID: d44a7031cabc
Revises: 1f090486fa45
Create Date: 2026-07-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d44a7031cabc"
down_revision = "1f090486fa45"
branch_labels = None
depends_on = None

# Frozen snapshot of the D-44 catalogue (key, name, group_key, base). Inline so the migration is
# self-contained (not coupled to app.services.category_service.CATEGORY_SEED, which may evolve).
_ATOMIC: list[tuple[str, str, str, int]] = [
    ("TOPS_TSHIRTS", "Футболки и майки", "TOPS", 6),
    ("TOPS_SHIRTS", "Рубашки и блузки", "TOPS", 6),
    ("TOPS_SWEATERS", "Свитеры и кофты", "TOPS", 6),
    ("TOPS_HOODIES", "Худи и свитшоты", "TOPS", 6),
    ("TOPS_TOPS", "Топы", "TOPS", 6),
    ("BOTTOMS_JEANS", "Джинсы", "BOTTOMS", 6),
    ("BOTTOMS_PANTS", "Брюки", "BOTTOMS", 6),
    ("BOTTOMS_SKIRTS", "Юбки", "BOTTOMS", 6),
    ("BOTTOMS_SHORTS", "Шорты", "BOTTOMS", 6),
    ("BOTTOMS_LEGGINGS", "Легинсы", "BOTTOMS", 6),
    ("DRESSES_DRESSES", "Платья", "DRESSES", 9),
    ("DRESSES_JUMPSUITS", "Комбинезоны", "DRESSES", 9),
    ("DRESSES_SUNDRESSES", "Сарафаны", "DRESSES", 9),
    ("OUTERWEAR_JACKETS", "Куртки", "OUTERWEAR", 12),
    ("OUTERWEAR_COATS", "Пальто", "OUTERWEAR", 12),
    ("OUTERWEAR_PUFFERS", "Пуховики и парки", "OUTERWEAR", 12),
    ("OUTERWEAR_RAINCOATS", "Плащи и ветровки", "OUTERWEAR", 12),
    ("OUTERWEAR_VESTS", "Жилеты", "OUTERWEAR", 9),
    ("FOOTWEAR_SNEAKERS", "Кроссовки и кеды", "FOOTWEAR", 9),
    ("FOOTWEAR_BOOTS", "Ботинки и сапоги", "FOOTWEAR", 9),
    ("FOOTWEAR_SHOES", "Туфли", "FOOTWEAR", 9),
    ("FOOTWEAR_SANDALS", "Босоножки", "FOOTWEAR", 9),
    ("FOOTWEAR_HOME", "Домашняя обувь", "FOOTWEAR", 3),
    ("BAGS_BAGS", "Сумки", "BAGS", 9),
    ("BAGS_BACKPACKS", "Рюкзаки", "BAGS", 9),
    ("BAGS_CLUTCHES", "Клатчи и кошельки", "BAGS", 6),
    ("ACC_HATS", "Шапки", "ACCESSORIES", 3),
    ("ACC_SCARVES", "Шарфы и платки", "ACCESSORIES", 3),
    ("ACC_GLOVES", "Перчатки", "ACCESSORIES", 3),
    ("ACC_BELTS", "Ремни", "ACCESSORIES", 3),
    ("ACC_GLASSES", "Очки", "ACCESSORIES", 3),
    ("ACC_JEWELRY", "Украшения", "ACCESSORIES", 3),
    ("UNDER_UNDERWEAR", "Бельё", "UNDERWEAR_HOME", 3),
    ("UNDER_SLEEPWEAR", "Пижамы и халаты", "UNDERWEAR_HOME", 3),
    ("UNDER_SOCKS", "Носки и колготки", "UNDERWEAR_HOME", 3),
    ("SWIM_SWIMSUITS", "Купальники", "SWIMWEAR", 6),
    ("SWIM_BEACHWEAR", "Пляжная одежда", "SWIMWEAR", 6),
    ("KIDS_CLOTHING", "Детская одежда", "KIDS", 6),
    ("KIDS_OUTERWEAR", "Детская верхняя одежда", "KIDS", 6),
    ("KIDS_FOOTWEAR", "Детская обувь", "KIDS", 6),
    ("KIDS_ACCESSORIES", "Детские аксессуары", "KIDS", 3),
]

# retired broad key -> default new atomic (1:1). Splits handled separately by title keyword.
_REMAP: dict[str, str] = {
    "ACCESSORIES": "ACC_JEWELRY",
    "KIDSWEAR": "KIDS_CLOTHING",
    "DRESSES": "DRESSES_DRESSES",
    "FOOTWEAR": "FOOTWEAR_SNEAKERS",
    "BAGS": "BAGS_BAGS",
    "OUTERWEAR": "OUTERWEAR_JACKETS",
    "NIGHTWEAR": "UNDER_SLEEPWEAR",
    "SWIMWEAR": "SWIM_SWIMSUITS",
    "FORMAL_ACCESSORIES": "ACC_JEWELRY",
}
_RETIRED = list(_REMAP) + ["TOPS_BOTTOMS", "SPORTSWEAR"]
_BOTTOMS_RE = r"(джинс|брюк|юбк|шорт|легинс|лосин|штан)"

_OLD_SEED = [  # for downgrade only
    ("ACCESSORIES", "Аксессуары", 3),
    ("TOPS_BOTTOMS", "Верх и низ", 6),
    ("KIDSWEAR", "Детское", 6),
    ("DRESSES", "Платья", 9),
    ("FOOTWEAR", "Обувь", 9),
    ("BAGS", "Сумки", 9),
    ("OUTERWEAR", "Верхняя одежда", 12),
    ("SPORTSWEAR", "Спортивная одежда", 6),
    ("NIGHTWEAR", "Бельё и ночная одежда", 3),
    ("SWIMWEAR", "Купальники и пляжная одежда", 6),
    ("FORMAL_ACCESSORIES", "Аксессуары для праздников", 6),
]
# group -> old broad key (downgrade remap)
_GROUP_TO_OLD = {
    "TOPS": "TOPS_BOTTOMS",
    "BOTTOMS": "TOPS_BOTTOMS",
    "DRESSES": "DRESSES",
    "OUTERWEAR": "OUTERWEAR",
    "FOOTWEAR": "FOOTWEAR",
    "BAGS": "BAGS",
    "ACCESSORIES": "ACCESSORIES",
    "UNDERWEAR_HOME": "NIGHTWEAR",
    "SWIMWEAR": "SWIMWEAR",
    "KIDS": "KIDSWEAR",
}


def _quoted(keys: list[str]) -> str:
    """Inline a list of trusted slug constants as a SQL IN-list (no user input)."""
    return ", ".join(f"'{k}'" for k in keys)


def upgrade() -> None:
    op.add_column(
        "categories", sa.Column("group_key", sa.String(40), nullable=False, server_default="")
    )
    op.add_column(
        "categories", sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0")
    )
    op.create_index("ix_categories_group_key", "categories", ["group_key"])

    cats = sa.table(
        "categories",
        sa.column("key", sa.String),
        sa.column("name", sa.String),
        sa.column("group_key", sa.String),
        sa.column("base_price_points", sa.Integer),
        sa.column("sort_order", sa.Integer),
    )
    op.bulk_insert(
        cats,
        [
            {"key": k, "name": n, "group_key": g, "base_price_points": b, "sort_order": i}
            for i, (k, n, g, b) in enumerate(_ATOMIC)
        ],
    )

    for old, new in _REMAP.items():
        op.execute(
            sa.text(
                "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = :new) "
                "WHERE category_id = (SELECT id FROM categories WHERE key = :old)"
            ).bindparams(new=new, old=old)
        )
    # Splits by title keyword (bottoms words → BOTTOMS_*, else a generic top).
    op.execute(
        sa.text(
            "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = "
            "CASE WHEN lower(coalesce(title,'')) ~ :re THEN 'BOTTOMS_PANTS' ELSE 'TOPS_TSHIRTS' END) "
            "WHERE category_id = (SELECT id FROM categories WHERE key = 'TOPS_BOTTOMS')"
        ).bindparams(re=_BOTTOMS_RE)
    )
    op.execute(
        sa.text(
            "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = "
            "CASE WHEN lower(coalesce(title,'')) ~ :re THEN 'BOTTOMS_LEGGINGS' ELSE 'TOPS_TSHIRTS' END)"
            " WHERE category_id = (SELECT id FROM categories WHERE key = 'SPORTSWEAR')"
        ).bindparams(re=_BOTTOMS_RE)
    )

    # Retire the old broad keys. FK is RESTRICT (no ondelete) → a leftover reference fails loudly
    # rather than orphaning silently. That's the intended guard.
    op.execute(f"DELETE FROM categories WHERE key IN ({_quoted(_RETIRED)})")


def downgrade() -> None:
    old = sa.table(
        "categories",
        sa.column("key", sa.String),
        sa.column("name", sa.String),
        sa.column("base_price_points", sa.Integer),
    )
    op.bulk_insert(
        old,
        [{"key": k, "name": n, "base_price_points": b} for k, n, b in _OLD_SEED],
    )
    # Remap items back to the old broad key by group (lossy: SPORTSWEAR/FORMAL_ACCESSORIES not
    # reconstructed — acceptable for a dev/alpha rollback).
    for group, old_key in _GROUP_TO_OLD.items():
        op.execute(
            sa.text(
                "UPDATE items SET category_id = (SELECT id FROM categories WHERE key = :old) "
                "WHERE category_id IN (SELECT id FROM categories WHERE group_key = :grp)"
            ).bindparams(old=old_key, grp=group)
        )
    op.execute(f"DELETE FROM categories WHERE key IN ({_quoted([a[0] for a in _ATOMIC])})")
    op.drop_index("ix_categories_group_key", table_name="categories")
    op.drop_column("categories", "sort_order")
    op.drop_column("categories", "group_key")
