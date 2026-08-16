"""D-67 photo auto-detect contract. A bare suggestion — both fields independently nullable; the
client applies it ONLY to an empty field (fill-only-if-empty is client-owned). `group_key` is one
of the 10 wardrobe type-groups (CATEGORY_GROUP_KEYS); the client maps it to its flow (feed →
CategoryPicker section; wardrobe → 4-group collapse)."""

from __future__ import annotations

from pydantic import BaseModel


class VisionDetectRead(BaseModel):
    group_key: str | None = None
    title: str | None = None
    # D-94: id кастомной категории юзера, если Haiku счёл, что вещь по смыслу подходит на неё.
    custom_category_id: int | None = None
