"""Category contract (D-44: atomic categories + type-groups)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    group_key: str  # D-44: which type-group this atomic category belongs to
    base_price_points: int
    sort_order: int


class CategoryGroupRead(BaseModel):
    key: str
    name: str  # RU section header for the picker


class CategoryCatalog(BaseModel):
    """The picker's data: groups (section headers, ordered) + atomic categories (ordered by
    sort_order, each carrying its group_key). D-44 replaced the old flat `list[CategoryRead]`."""

    groups: list[CategoryGroupRead]
    categories: list[CategoryRead]
