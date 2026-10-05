"""TryOnResult — сохранённый результат ОДИНОЧНОЙ примерки (аудит 2.4).

Примерки образа persist'ились всегда (`Look.tryon_result_key`), а одиночные жили только в
presigned-ссылке ответа: не доехал ответ, протухла ссылка или человек закрыл экран — единица
списана, картинка недостижима навсегда. Оферта п. 2.8/2.9 при этом обещает, что результат
доступен «в учётной записи», а п. 5.2 разрешает потребовать повторную услугу за дефектный
результат — по несохранённой картинке разбирать было нечего.

Хранится ключ в приватном бакете (РФ), ссылка пересоздаётся при выдаче. Удаляется вместе с
учётной записью (`account_service`).
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class TryOnResult(Base, IdCreatedMixin):
    __tablename__ = "tryon_results"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Вещь могла быть удалена или отдана — результат от этого не перестаёт быть результатом.
    item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="SET NULL")
    )
    # Примерка товара магазина из ленты Shop (05.10): у такой строки `item_id` пуст, и наоборот.
    # Товар мог уйти из каталога — результат остаётся результатом, как у вещи.
    shop_product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL")
    )
    result_key: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        Index("ix_tryon_results_user_created", "user_id", "created_at"),
        # FK с ON DELETE SET NULL без индекса = скан таблицы на каждом удалении вещи.
        Index("ix_tryon_results_item", "item_id"),
        # То же для товара: чистка каталога удаляет карточки пачками. Частичный: строк с товаром
        # меньшинство, а пустые значения индексу не нужны.
        Index(
            "ix_tryon_results_shop_product",
            "shop_product_id",
            postgresql_where=text("shop_product_id IS NOT NULL"),
        ),
    )
