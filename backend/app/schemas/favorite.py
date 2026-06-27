"""Favorites contract (D-18). `state` drives the card badge + button on the client."""

from __future__ import annotations

from pydantic import BaseModel

from app.models.enums import ItemCondition


class FavoriteItemRead(BaseModel):
    item_id: int
    title: str
    photos: list[str]
    price_points: int
    condition: ItemCondition | None
    category_name: str
    distance_bucket: str
    # available → «Хочу забрать»; pending → «На рассмотрении»; reserved → «Забронировано»;
    # gone → «Отдано»; mine → у тебя активная сделка (показывается в «Активные сделки»).
    state: str
