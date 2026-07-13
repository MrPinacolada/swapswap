"""Category contract (D-44: atomic categories + type-groups; D-52: size scales)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.models.enums import SizeScale


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    group_key: str  # D-44: which type-group this atomic category belongs to
    base_price_points: int
    sort_order: int
    # D-52: the size axis this atomic uses (→ size_scales[scale] chips), or null = no size step.
    size_scale: SizeScale | None = None


class CategoryGroupRead(BaseModel):
    key: str
    name: str  # RU section header for the picker


class SizeOptionRead(BaseModel):
    """D-52: one size chip — `code` is the ItemSize value sent back, `label` the RU display."""

    code: str
    label: str


class CategoryCatalog(BaseModel):
    """The picker's data: groups (section headers, ordered) + atomic categories (ordered by
    sort_order, each carrying its group_key). D-44 replaced the old flat `list[CategoryRead]`.
    D-52: `size_scales` maps a scale key → its ordered chips, so mobile never hardcodes sizes."""

    groups: list[CategoryGroupRead]
    categories: list[CategoryRead]
    size_scales: dict[str, list[SizeOptionRead]]
