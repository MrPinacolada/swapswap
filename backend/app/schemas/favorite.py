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
    # B-55: obfuscated pickup zone («примерно здесь»), shown in the detail sheet. The true point is
    # NEVER sent — only the circle (approx_* set iff has_precise_location; centre shifted off it).
    has_precise_location: bool = False
    approx_lat: float | None = None
    approx_lon: float | None = None
    approx_radius_m: int | None = None
    # PM-gate 2026-07-15: «есть кадр, пригодный для примерки»; false → дисклеймер в detail-шите.
    tryon_photo_ok: bool | None = None
    # D-57: type-group — detail-шит гейтит try-on по fit-группам (KIDS/обувь/сумки — нельзя),
    # зеркало FeedItemRead.group_key.
    group_key: str | None = None
