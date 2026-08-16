"""WardrobeCustomCategory — пользовательская «полка» гардероба (D-94). Живёт ПОВЕРХ тонкой
10-групповой таксономии: wardrobe_items.group_key сохраняет модераторскую группу (примерка/слоты
образов от неё зависят), а custom_category_id несёт юзерскую категоризацию для фильтров и пикеров.

Имя уходит в Haiku-промпт детекта (семантический матчинг) → на входе жёсткая нормализация
(см. wardrobe_service._normalize_custom_name): whitelist символов, ≤24, схлоп пробелов.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class WardrobeCustomCategory(Base, IdCreatedMixin):
    __tablename__ = "wardrobe_custom_categories"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(24), nullable=False)

    __table_args__ = (
        # Дубли имён без регистра — одна «Сумки» на юзера; создание идемпотентно (сервис
        # возвращает существующую), индекс ловит только гонку.
        Index(
            "uq_wardrobe_custom_cat_user_name",
            "user_id",
            text("lower(name)"),
            unique=True,
        ),
    )
