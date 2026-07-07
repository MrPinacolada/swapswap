"""Favorites: the right-swipe target (D-18). Zero-cost, no hold. GET derives the
badge state. Thin router; logic in favorite_service."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, SessionDep, StorageDep
from app.core.config import get_settings
from app.schemas.favorite import FavoriteItemRead
from app.services import favorite_service
from app.services.geo import distance_bucket, obfuscate_point

router = APIRouter(prefix="/favorites", tags=["favorites"])
_settings = get_settings()


@router.post("/{item_id}", status_code=204, response_class=Response)
async def add_favorite(item_id: int, user: CurrentUser, session: SessionDep) -> Response:
    await favorite_service.add_favorite(session, user_id=user.id, item_id=item_id)
    await session.commit()
    return Response(status_code=204)


@router.delete("/{item_id}", status_code=204, response_class=Response)
async def remove_favorite(item_id: int, user: CurrentUser, session: SessionDep) -> Response:
    await favorite_service.remove_favorite(session, user_id=user.id, item_id=item_id)
    await session.commit()
    return Response(status_code=204)


@router.get("", response_model=list[FavoriteItemRead])
async def list_favorites(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[FavoriteItemRead]:
    views = await favorite_service.list_favorites(session, user_id=user.id)
    out: list[FavoriteItemRead] = []
    for v in views:
        # B-55: expose only the obfuscated circle, and only for a real pin (never the true lat/lon).
        approx_lat = approx_lon = None
        approx_radius = None
        if v.geo_pinned and v.lat is not None and v.lon is not None:
            approx_lat, approx_lon, approx_radius = obfuscate_point(
                _settings.item_geo_secret, v.owner_id, v.lat, v.lon
            )
        out.append(
            FavoriteItemRead(
                item_id=v.item_id,
                title=v.title,
                photos=[storage.url(v.photo_keys[0])] if v.photo_keys else [],
                price_points=v.price_points,
                condition=v.condition,
                category_name=v.category_name,
                distance_bucket=distance_bucket(user.district, v.item_district),
                state=v.state,
                has_precise_location=v.geo_pinned,
                approx_lat=approx_lat,
                approx_lon=approx_lon,
                approx_radius_m=approx_radius,
            )
        )
    return out
