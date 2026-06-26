"""User contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    phone: str
    name: str | None
    avatar_url: str | None
    rating: float
    city: str | None
    district: str | None


class UserUpdate(BaseModel):
    """Geo-denied fallback: pick a district manually. district is validated server-side
    against the supported set; lat/lon optional + range-clamped."""

    district: str
    lat: float | None = None
    lon: float | None = None
