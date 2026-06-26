"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

import jwt
from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.security import decode_token
from app.models.user import User
from app.services.storage import StorageProvider, make_storage
from app.workers.enqueue import enqueue_moderation

_storage: StorageProvider = make_storage(get_settings())
ModerationEnqueuer = Callable[[int], Awaitable[None]]


async def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    session: AsyncSession = Depends(get_session),
) -> User:
    """Resolve the bearer access token to a User. 401 on any problem."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Нужна авторизация.", 401)
    token = authorization[7:].strip()
    try:
        user_id = decode_token(token, "access")
    except jwt.InvalidTokenError as exc:
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401) from exc
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("unauthorized", "Профиль не найден.", 401)
    return user


def get_storage() -> StorageProvider:
    return _storage


def get_moderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_moderation


CurrentUser = Annotated[User, Depends(get_current_user)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]
EnqueueDep = Annotated[ModerationEnqueuer, Depends(get_moderation_enqueuer)]
