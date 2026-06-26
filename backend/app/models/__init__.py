"""Import all models so Base.metadata is fully populated (Alembic autogenerate, tests)."""

from app.models.base import Base
from app.models.category import Category
from app.models.enums import (
    InterestStatus,
    ItemCondition,
    ItemStatus,
    ItemType,
    PointsTxType,
)
from app.models.interest import Interest
from app.models.item import Item
from app.models.points_transaction import PointsTransaction
from app.models.swipe_left import SwipeLeft
from app.models.user import User

__all__ = [
    "Base",
    "Category",
    "Interest",
    "InterestStatus",
    "Item",
    "ItemCondition",
    "ItemStatus",
    "ItemType",
    "PointsTransaction",
    "PointsTxType",
    "SwipeLeft",
    "User",
]
