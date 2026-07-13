"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, Header
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory, get_session
from app.core.errors import AppError
from app.core.redis import redis as _redis
from app.core.security import decode_token
from app.models.user import User
from app.services.storage import StorageProvider, make_storage
from app.workers.enqueue import enqueue_moderation, enqueue_remoderation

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
    if user.deleted_at is not None:  # account deleted (D-33) → block auth everywhere
        raise AppError("account_deleted", "Аккаунт удалён.", 403)
    return user


async def get_active_user(user: User = Depends(get_current_user)) -> User:
    """A signed-in user who is NOT under a temp-ban (D-22). Gate for actions a banned
    fraudster must not take: «Хочу забрать» (request) and accept."""
    if user.banned_until is not None and user.banned_until > datetime.now(UTC):
        raise AppError("account_banned", "Аккаунт временно ограничен из-за нарушения.", 403)
    return user


async def get_moderator(user: User = Depends(get_current_user)) -> User:
    """A signed-in moderator (D-24). Role lives in the DB (User.is_moderator), read per
    request — not encoded in the JWT — so revocation is immediate. 403 otherwise."""
    if not user.is_moderator:
        raise AppError("forbidden", "Недостаточно прав.", 403)
    return user


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """The session FACTORY (not a request session) for services that open their own
    transaction — the points/interest atomic pattern. Overridable in tests."""
    return SessionFactory


def get_redis() -> Redis:
    """Valkey client (rate-limit, ephemeral). Overridable in tests with a per-test client."""
    return _redis


def get_storage() -> StorageProvider:
    return _storage


def get_moderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_moderation


def get_remoderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_remoderation


CurrentUser = Annotated[User, Depends(get_current_user)]
ActiveUser = Annotated[User, Depends(get_active_user)]
ModeratorUser = Annotated[User, Depends(get_moderator)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SessionmakerDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]
RedisDep = Annotated[Redis, Depends(get_redis)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]
EnqueueDep = Annotated[ModerationEnqueuer, Depends(get_moderation_enqueuer)]
RemoderateDep = Annotated[ModerationEnqueuer, Depends(get_remoderation_enqueuer)]
