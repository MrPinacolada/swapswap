"""Test fixtures. Points-ledger atomicity needs REAL Postgres (advisory locks,
ON CONFLICT) — SQLite can't stand in. Each test gets a fresh schema."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.deps import (
    get_bg_removal_enqueuer,
    get_moderation_enqueuer,
    get_redis,
    get_remoderation_enqueuer,
    get_session_factory,
    get_storage,
)
from app.core.config import get_settings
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


@pytest.fixture(autouse=True)
def _stub_neuro_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """B-40: keep the neuro kill-switch OFF in tests. get_settings() reads backend/.env
    (NEURO_PROVIDER=anthropic + a real key), and moderate_item_text would otherwise fire LIVE
    Anthropic calls during every moderation test. Force the cached Settings to stub via a setattr on
    the singleton — NOT cache_clear(), which would wipe other tests' settings overrides (e.g. the
    tryon cap on line 153)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "neuro_provider", "stub")


@pytest.fixture(autouse=True)
def _stub_bg_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-66: keep background removal on the stub in tests — the real onnx provider would load the
    U2Net model and run onnxruntime on every wardrobe add, slowing the suite. Same setattr-on-
    singleton trick as _stub_neuro_provider (never cache_clear — it wipes other overrides)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "bg_removal_provider", "stub")


@pytest.fixture(autouse=True)
def _stub_tryon_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-07-24: backend/.env теперь несёт TRYON_PROVIDER=fashn + живой ключ (dev-примерка), и
    без этой фикстуры worker-тесты look try-on шлют РЕАЛЬНЫЕ fashn-сабмиты с фейковыми байтами
    (шаг падает → ложные look:tryon_failed). Тот же setattr-on-singleton, что и выше."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "tryon_provider", "disabled")


@pytest.fixture(autouse=True)
def _clear_rate_limits() -> None:
    """Rate-limit state lives in Valkey (rl:* keys). The per-test schema rebuild resets the
    user-id sequence, so ids (and thus rate-limit keys) collide across tests — clear them
    before EACH test. Sync client: the async singleton can't cross pytest-asyncio's per-test
    event loops."""
    import redis as redis_sync

    from app.core.config import get_settings

    client = redis_sync.from_url(get_settings().redis_url)
    # rl:* rate-limit · reminder:* Sprint-6 dedup (D-26 M-1) · sms:* SMS cooldown/daily-count
    # (the consent happy-path test drives the real /auth/request-code path — clear so a fast
    # local re-run doesn't trip the 60s cooldown / 3-per-day cap).
    for pattern in (
        "rl:*", "reminder:*", "sms:*", "tryon:*", "look_tryon:*",  # §4.1 in-flight-лок примерки
        "upload:*", "feed:*", "report:*", "watched:*",
        "admin:*",  # QS-M10: admin-token revocation denylist
        "reactivate:*",  # QS-L3: account-reactivation tickets
        "analytics:*",  # D-60: client_event_id dedup (детерминированные id в тестах)
        "user-report:*",  # D-63: user-report daily quota + 24h per-pair dedup
        "vision:*",  # D-67: per-user daily auto-detect quota
        "feedback:*",  # D-72: per-user daily feedback quota (ids collide across per-test schemas)
        "tg:*",  # D-73: TG-фолбэк — тикеты/cooldown/дедуп апдейтов (телефоны совпадают в тестах)
        "ops:*",  # D-74: кэш /health/deep — иначе degraded-тест ест кэш ok-теста
        "seed:*",  # D-86: jti живого доступа к посевному аккаунту (id повторяются между тестами)
        "chat:*",  # D-80: дедуп client_message_id при отправке фото в чат
        # Security review 2026-08-19 (H-4/MED-3): дневные бакеты загрузок в гардероб и примерок
        # образа. `look_tryon:*` выше НЕ покрывает `look:tryon:*` — разные префиксы.
        "wardrobe:*", "look:*",
    ):
        for key in client.scan_iter(match=pattern):
            client.delete(key)
    client.close()


@pytest.fixture
def mem_storage() -> MemoryStorageProvider:
    return MemoryStorageProvider()


@pytest.fixture
def enqueued() -> list[int]:
    return []


@pytest.fixture
def remoderated() -> list[int]:
    return []


@pytest.fixture
def bg_enqueued() -> list[int]:
    return []


@pytest_asyncio.fixture
async def api(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enqueued: list[int],
    remoderated: list[int],
    bg_enqueued: list[int],
) -> AsyncIterator[httpx.AsyncClient]:
    """ASGI client with DB session, storage (memory) and the job enqueuers overridden."""

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sm() as session:
            yield session

    async def _enqueue(item_id: int) -> None:
        enqueued.append(item_id)

    async def _remoderate(item_id: int) -> None:
        remoderated.append(item_id)

    async def _bg_enqueue(item_id: int) -> None:
        bg_enqueued.append(item_id)

    # Fresh Valkey client bound to THIS test's event loop (the global async singleton can't be
    # reused across pytest-asyncio's per-test loops → "Event loop is closed").
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_session_factory] = lambda: sm  # atomic services → test engine
    app.dependency_overrides[get_redis] = lambda: test_redis
    app.dependency_overrides[get_storage] = lambda: mem_storage
    app.dependency_overrides[get_moderation_enqueuer] = lambda: _enqueue
    app.dependency_overrides[get_remoderation_enqueuer] = lambda: _remoderate
    app.dependency_overrides[get_bg_removal_enqueuer] = lambda: _bg_enqueue
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await test_redis.aclose()
    app.dependency_overrides.clear()
