"""Async SQLAlchemy engine + session factory + FastAPI dependency."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

settings = get_settings()

engine: AsyncEngine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    future=True,
    # Security 04.10 (H-1): без этого любая ошибка SQL уносит в трейсбек значения параметров —
    # строку tsquery из слов запроса рядом с `user_id`, телефоны, токены. Сам текст SQL остаётся.
    hide_parameters=True,
)

SessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def atomic(sm: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """Одна транзакция на мутацию и связанную с ней смену статусов.

    Жила в `points_service` (D-07: строка журнала баллов и смена статуса сделки коммитятся вместе),
    но ею давно пользуются вход и чат, а в SWAP 2.0 — бюджеты и подписки; баллы при этом уходят
    вместе с Даром. Переехала сюда (волна 0, §3.2), `points_service.atomic` остаётся реэкспортом.
    """
    async with sm() as session, session.begin():
        yield session


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Request-scoped session. Routers depend on this; services receive the session."""
    async with SessionFactory() as session:
        yield session
