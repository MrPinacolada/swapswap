"""Import all models so Base.metadata is fully populated (Alembic autogenerate, tests)."""

from app.models.base import Base
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    ItemCondition,
    ItemStatus,
    ItemType,
    PointsTxType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.models.user_consent import UserConsent

__all__ = [
    "Base",
    "Category",
    "ChatMessage",
    "Deal",
    "DealStatus",
    "Favorite",
    "Item",
    "ItemCondition",
    "ItemStatus",
    "ItemType",
    "PointsTransaction",
    "PointsTxType",
    "SwipeLeft",
    "User",
    "UserConsent",
]
