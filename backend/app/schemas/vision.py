"""D-67 photo auto-detect contract. A bare suggestion — every field independently nullable; the
client applies it ONLY to an empty field (fill-only-if-empty is client-owned). `group_key` is one
of the 10 wardrobe type-groups (CATEGORY_GROUP_KEYS); the client maps it to its flow (feed →
CategoryPicker section; wardrobe → 4-group collapse)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import WardrobeWarmth


class VisionDetectRead(BaseModel):
    group_key: str | None = None
    title: str | None = None
    # D-94: id кастомной категории юзера, если Haiku счёл, что вещь по смыслу подходит на неё.
    custom_category_id: int | None = None
    # D-118: утепление вещи — вход погодного подбора. null = «не разобрали», и это штатно:
    # такая вещь считается по кривой своей группы, ровно как до D-118.
    warmth: WardrobeWarmth | None = None
    # B-77 этап 2: атомарная категория (Category.key), консистентная с group_key (гейт FR-5.2
    # в провайдере). Клиент прокидывает её при создании OWN-вещи — на ней стоят штраф открытости
    # и дефолт тепла. null = «не уверены», вещь живёт без атомика, как до B-77.
    category_key: str | None = None
    # §12.2 (feed-signals.md): девять визуальных осей — провалидированный `parse_visual_attrs`
    # блок тем же ответом того же вызова. {} = модель не назвала ни одной оси (штатно: стаб,
    # обрезанный вывод). Клиент придерживает блок и эхом шлёт при создании OWN-вещи; эхо на
    # записи перевалидируется сервером заново (недоверенный вход — прецедент category_key).
    visual_attrs: dict[str, Any] = Field(default_factory=dict)
