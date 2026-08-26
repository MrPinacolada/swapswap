"""LookItem — a WardrobeItem placed in a Look's slot (D-66). One item per slot EXCEPT ACCESSORY
(multiple allowed, capped in the service). Both FKs CASCADE: removing a look or a wardrobe item
frees the slot without a dangling row."""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, Float, ForeignKey, Index, Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import LookSlot


class LookItem(Base, IdCreatedMixin):
    __tablename__ = "look_items"

    look_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("looks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    wardrobe_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("wardrobe_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    slot: Mapped[LookSlot] = mapped_column(Enum(LookSlot, name="look_slot"), nullable=False)

    # D-119: ручная раскладка — ДЕЛЬТА к детерминированной позе сцены, а не абсолютная позиция.
    #
    # Почему дельта. Поза вещи считается на клиенте из состава образа (D-98: колонна слоёв, пальто
    # слева, обувь в углу). Записав абсолютные координаты, мы бы заморозили ту версию правил, при
    # которой человек двигал вещь: любая правка композиции — и его раскладка поехала бы вся. Дельта
    # переживает такие правки, потому что говорит «на столько-то В СТОРОНУ от того, где вещь и так
    # лежит».
    #
    # Единицы: dx/dy — доли размера кадра сцены (−1…1), НЕ пиксели: один и тот же образ рисуется
    # плиткой лукбука, полной сценой композера и карточкой ленты, и в пикселях раскладка разъехалась
    # бы между ними. scale — множитель к автоматическому размеру (0.5…2), deg — градусы ПОВЕРХ
    # наклона из позы.
    #
    # ВСЕ ЧЕТЫРЕ NULL ≡ поведение до D-119, до последнего пикселя. Это гарантия миграции: старые
    # строки не трогаются и рисуются ровно так же (тот же приём, что у `warmth`, D-118).
    layout_dx: Mapped[float | None] = mapped_column(Float)
    layout_dy: Mapped[float | None] = mapped_column(Float)
    layout_scale: Mapped[float | None] = mapped_column(Float)
    layout_deg: Mapped[float | None] = mapped_column(Float)
    # Вынос вещи на передний план тапом (owner 2026-08-26). Хранится СЧЁТЧИКОМ, а не булевым
    # «наверху»: вынесенных вещей может быть несколько, и важно, какая из них выше — та, которую
    # тронули позже. NULL = вещь не выносили, порядок слоёв берётся семантический (D-98: как
    # надевают). Семантику это не отменяет, а перекрывает точечно там, где человек попросил.
    layout_z: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        # One item per slot — except ACCESSORY (multiple, capped in the service). Partial unique
        # enforces the single-slot invariant for TOP/BOTTOM/DRESS/OUTERWEAR/FOOTWEAR/BAG.
        Index(
            "uq_look_slot_single",
            "look_id",
            "slot",
            unique=True,
            postgresql_where=text("slot != 'ACCESSORY'"),
        ),
    )
