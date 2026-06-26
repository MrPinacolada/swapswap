"""Shared FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import AppError
from app.core.security import decode_token
from app.models.user import User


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


CurrentUser = Annotated[User, Depends(get_current_user)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
