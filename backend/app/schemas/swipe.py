"""Swipe request bodies. Right → favorite, left → skip (D-18)."""

from __future__ import annotations

from pydantic import BaseModel


class SwipeRightIn(BaseModel):
    item_id: int


class SwipeLeftIn(BaseModel):
    item_id: int
