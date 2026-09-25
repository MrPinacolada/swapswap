"""Item pricing (D-02). price_points = round(Category.base_price_points × condition_factor),
snapshotted onto the Item at publish (after moderation sets the condition).

Condition factors are kept as exact rationals and rounded half-up with integer-only math —
no float anywhere in the points path (CLAUDE.md note #5).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.models.enums import ItemCondition

if TYPE_CHECKING:
    from app.models.item import Item

# D-02: NEW 1.6 · LIKE_NEW 1.35 · GOOD 1.15 · FAIR 0.8, as (numerator, denominator).
# LIKE_NEW=27/20 chosen so every category base yields a distinct integer from NEW and GOOD
# (no collisions across the 7 bases — business-analyst verification, B-05).
_CONDITION_FACTOR: dict[ItemCondition, tuple[int, int]] = {
    ItemCondition.NEW: (8, 5),
    ItemCondition.LIKE_NEW: (27, 20),
    ItemCondition.GOOD: (23, 20),
    ItemCondition.FAIR: (4, 5),
}


def compute_price_points(base_price_points: int, condition: ItemCondition) -> int:
    """round(base × factor), half-up, integer-only."""
    num, den = _CONDITION_FACTOR[condition]
    return (2 * base_price_points * num + den) // (2 * den)


def condition_factor(condition: ItemCondition) -> float:
    """Множитель состояния как число — ТОЛЬКО для показа человеку (админка D-85).

    В расчёте цены float не участвует и участвовать не должен (CLAUDE.md №5): там точные
    рациональные и целочисленная арифметика выше. Здесь он нужен, чтобы модератор видел не
    голый результат, а откуда он взялся: «база 6 × 1.15 = 7»."""
    num, den = _CONDITION_FACTOR[condition]
    return num / den


#: D-150: ниже одного балла цену не опускаем — нулевые HOLD/CREDIT сломали бы инвариант знаков
#: журнала (HOLD < 0, CREDIT > 0) и сам смысл «вещь стоит баллов» (владелец 2026-09-24: «ноль
#: нельзя, минимум 1»).
MIN_PRICE_POINTS = 1


def apply_prices(item: Item, system_price: int) -> None:
    """Поставить системную цену (D-02) и пересчитать итоговую `price_points` = min(system, owner).

    Единственное место, где рождается `price_points` после модерации. Выбор отдающего
    (`owner_price_points`) сохраняется, пока он не выше новой шкалы; если модератор понизил
    состояние и системная цена стала ниже выбора — действует системная (снижать можно, поднимать
    выше шкалы нельзя), а выбор забывается, чтобы не «всплыл» выше шкалы при следующей правке."""
    item.system_price_points = system_price
    owner = item.owner_price_points
    if owner is not None and owner < system_price:
        item.price_points = max(owner, MIN_PRICE_POINTS)
    else:
        item.owner_price_points = None
        item.price_points = system_price
