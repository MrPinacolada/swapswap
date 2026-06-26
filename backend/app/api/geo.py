"""Geo lookups: the cities a user may pick (geo-denied manual fallback, D-17)."""

from __future__ import annotations

from fastapi import APIRouter

from app.services.geo import SUPPORTED_CITIES

router = APIRouter(prefix="/geo", tags=["geo"])


@router.get("/cities", response_model=list[str])
async def cities() -> list[str]:
    return SUPPORTED_CITIES
