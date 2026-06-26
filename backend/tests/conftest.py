"""Test fixtures. Points-ledger atomicity needs REAL Postgres (advisory locks,
ON CONFLICT) — SQLite can't stand in. Each test gets a fresh schema."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.deps import get_moderation_enqueuer, get_storage
from app.core.db import get_session
from app.main import app
from app.models import Base
from app.services.storage import MemoryStorageProvider

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://bob@localhost:5432/swap_test"
)


@pytest_asyncio.fixture
async def sm() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def mem_storage() -> MemoryStorageProvider:
    return MemoryStorageProvider()


@pytest.fixture
def enqueued() -> list[int]:
    return []


@pytest_asyncio.fixture
async def api(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enqueued: list[int],
) -> AsyncIterator[httpx.AsyncClient]:
    """ASGI client with DB session, storage (memory) and the moderation enqueuer overridden."""

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sm() as session:
            yield session

    async def _enqueue(item_id: int) -> None:
        enqueued.append(item_id)

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_storage] = lambda: mem_storage
    app.dependency_overrides[get_moderation_enqueuer] = lambda: _enqueue
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()
