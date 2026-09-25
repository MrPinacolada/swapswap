"""ItemFeatures — типизированные признаки вещи Даром (план ленты 25.09, Ф3 «item_features»).

Нейромодерация размечает у вещи девять визуальных осей (§12.2) и кладёт их блоком в
`items.moderation_meta['visual_attrs']` — JSON, который никто не читал. Ранжированию (Ф4: цвет,
принт, силуэт в скоре; Ф6: пол и рост в Kids) нужен узкий столбцовый вид с проверенными
значениями, иначе каждый читатель заново валидировал бы JSON и заново решал, что считать мусором.

Решения схемы:
- `item_id` — PK и FK на items с CASCADE: признаки живут и умирают с вещью, отдельной истории у
  них нет (перемодерация перезаписывает строку целиком);
- `category_key` / `group_key` здесь НЕТ: D-107 разрешает менять категорию ACTIVE-вещи, копия
  разъехалась бы с источником. Категория берётся джойном items → categories;
- пишется ТОЛЬКО функцией `services/item_features.write_item_features` (её зовут
  `moderation_service` и `scripts/backfill_neuro.py`) и миграцией бэкфилла. Второго писателя нет;
- значения — из закрытых словарей `services/moderation.py` (`_ATTR_FIELDS`, `KIDS_GENDERS`),
  мусор становится NULL по своей оси и не трогает остальные;
- `low_confidence` — метка «модель сама не уверена» (attrs_confidence < 0,5 или не указана).
  Такие строки ХРАНЯТСЯ (иначе не измерить, как часто модель себе не верит), но в ранжирование
  не идут: читатели фильтруют `low_confidence = false`. Для цвета отдельная уверенность —
  `color_confidence` (у Даром модерация даёт одну оценку на блок, цвет её наследует; у Shop
  Sonnet отдаёт свою);
- `source` — кто записал: `moderation` (живой проход), `backfill` (разовый attrs-вызов
  backfill_neuro), `migration` (перенос из JSON миграцией); `version` — версия словаря осей.

ПД здесь нет: это описание вещи, а не человека. Пол детской вещи — про крой вещи, не про ребёнка
(ось спрашивается за флагом `moderation_kids_gender`, условие legal-гейта волны C).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ItemFeatures(Base):
    __tablename__ = "item_features"

    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    color_primary: Mapped[str | None] = mapped_column(String(20))
    color_secondary: Mapped[str | None] = mapped_column(String(20))
    print: Mapped[str | None] = mapped_column(String(20))
    silhouette: Mapped[str | None] = mapped_column(String(20))
    fit: Mapped[str | None] = mapped_column(String(20))
    length: Mapped[str | None] = mapped_column(String(20))
    material_look: Mapped[str | None] = mapped_column(String(20))
    style_tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), nullable=False, server_default=text("'{}'::varchar[]")
    )
    # Утепление (WardrobeWarmth). Модерация Даром его пока не размечает — колонка для паритета со
    # шкафом и Shop, NULL до появления оси.
    warmth: Mapped[str | None] = mapped_column(String(20))
    kids_gender: Mapped[str | None] = mapped_column(String(10))
    # Размер вещи (`items.size`, D-52) — код со шкалой в префиксе: APPAREL_44, KIDS_H_110 …
    size_code: Mapped[str | None] = mapped_column(String(40))
    attrs_confidence: Mapped[float | None] = mapped_column(Float)
    color_confidence: Mapped[float | None] = mapped_column(Float)
    low_confidence: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
