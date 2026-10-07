"""Образ из Telegram-канала для приложения (D-175, спека tg-autopost §6.3).

Обе ручки за авторизацией: смотрит только вошедший. `latest` объявлена раньше `{public_id}`,
иначе FastAPI принял бы слово «latest» за id. Обе — под анти-DoS-потолком на человека
(`ratelimit.enforce_post_look_read`, security L-5).
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, RedisDep, SessionDep, StorageDep
from app.core.ratelimit import enforce_post_look_read
from app.schemas.autopost import PostLookOut
from app.services.autopost import service as svc

router = APIRouter(prefix="/post-looks", tags=["post-looks"])


@router.get("/latest", response_model=PostLookOut | None)
async def latest_post_look(
    user: CurrentUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> PostLookOut | None:
    """Последний ОПУБЛИКОВАННЫЙ образ не старше 3 дней или `null` (§6.2 п.4)."""
    await enforce_post_look_read(redis, user_id=user.id)
    return await svc.latest_post_look(session, storage)


@router.get("/{public_id}", response_model=PostLookOut)
async def get_post_look(
    public_id: str, user: CurrentUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> PostLookOut:
    await enforce_post_look_read(redis, user_id=user.id)
    return await svc.get_post_look(session, storage, public_id[:16])
