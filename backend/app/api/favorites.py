"""Favorites: the right-swipe target (D-18). Zero-cost, no hold. GET derives the
badge state. Thin router; logic in favorite_service."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, RedisDep, SessionDep, StorageDep
from app.core.config import get_settings
from app.schemas.favorite import FavoriteItemRead
from app.services import favorite_service
from app.services.geo import distance_bucket, obfuscate_point
from app.ws.manager import manager

router = APIRouter(prefix="/favorites", tags=["favorites"])
_settings = get_settings()

_WATCHED_GUARD_TTL = 604_800  # 7d: «присматривается» fires once per item (the liquidity window)


@router.post("/{item_id}", status_code=204, response_class=Response)
async def add_favorite(
    item_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    owner_id = await favorite_service.add_favorite(session, user_id=user.id, item_id=item_id)
    await session.commit()
    # §7: on the item's FIRST interest, break the «выложила и молчок» silence with a gentle one-shot
    # nudge to the owner. Valkey nx-guard → «разовый» (never a stuck-looking counter).
    if owner_id is not None:
        fired = await redis.set(f"watched:{item_id}", "1", ex=_WATCHED_GUARD_TTL, nx=True)
        if fired:
            await manager.send_to_user(owner_id, {"type": "item:watched", "item_id": item_id})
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
        # UX-gate item 4: паритет с feed-карточкой (#41) — скрытый профиль не отдаёт owner_*.
        owner_hidden = v.owner_public_hidden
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
                tryon_photo_ok=v.tryon_photo_ok,
                group_key=v.group_key,
                owner_id=None if owner_hidden else v.owner_id,
                owner_name=None if owner_hidden else v.owner_name,
                owner_is_seed=(not owner_hidden and v.owner_is_seed),
                owner_avatar_url=(
                    None
                    if owner_hidden or not v.owner_avatar_key
                    else storage.url(v.owner_avatar_key)
                ),
            )
        )
    return out
