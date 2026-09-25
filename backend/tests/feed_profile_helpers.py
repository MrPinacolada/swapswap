"""Общие помощники тестов живого профиля (план ленты 25.09, волна C): люди, справочник категорий,
строки журналов напрямую (без API — нужны точные `created_at`), профиль и скор кандидата."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.category import Category
from app.models.enums import InteractionOutcome, ShopInteractionOutcome, TasteLane
from app.models.item_interaction import ItemInteraction
from app.models.shop_interaction import ShopInteraction
from app.models.user import User
from app.services import feed_profile
from app.services.feed_profile import CandidateFeatures, LiveProfile

SM = async_sessionmaker[AsyncSession]

CATS: tuple[tuple[str, str], ...] = (
    ("DRESSES_DRESSES", "DRESSES"),
    ("BOTTOMS_SKIRTS", "BOTTOMS"),
    ("BOTTOMS_JEANS", "BOTTOMS"),
    ("TOPS_TSHIRTS", "TOPS"),
    ("OUTERWEAR_COATS", "OUTERWEAR"),
    ("KIDS_CLOTHES", "KIDS"),
    ("KIDS_SHOES", "KIDS"),
)

DRESS = CandidateFeatures(id=1, group="DRESSES", atom="DRESSES_DRESSES")
SKIRT = CandidateFeatures(id=2, group="BOTTOMS", atom="BOTTOMS_SKIRTS")
TSHIRT = CandidateFeatures(id=3, group="TOPS", atom="TOPS_TSHIRTS")
COAT = CandidateFeatures(id=4, group="OUTERWEAR", atom="OUTERWEAR_COATS")
KIDS = CandidateFeatures(id=5, group="KIDS", atom="KIDS_CLOTHES")


def now() -> datetime:
    return datetime.now(UTC)


@pytest.fixture
def engine_on(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Мастер-флаг сбора и движок обеих лент включены; кэши процесса пусты (id повторяются между
    тестами). Только `monkeypatch.setattr` на синглтон, без `cache_clear()`."""
    s = get_settings()
    monkeypatch.setattr(s, "feed_signals_enabled", True)
    monkeypatch.setattr(s, "feed_profile_v2", "on")
    monkeypatch.setattr(s, "shop_profile_v2", "on")
    feed_profile.reset_caches()
    return s


@pytest_asyncio.fixture
async def r() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield client
    feed_profile.reset_caches()
    await client.aclose()


async def seed_categories(sm: SM) -> None:
    async with sm() as s, s.begin():
        for key, grp in CATS:
            s.add(Category(key=key, name=key.title(), base_price_points=9, group_key=grp))


async def user(sm: SM, phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def darom(
    sm: SM,
    uid: int,
    cat: str,
    outcome: InteractionOutcome,
    *,
    at: datetime,
    n: int = 1,
    item_id: int | None = None,
    **tele: Any,
) -> None:
    """n строк журнала Даром (каждая — своя пара: item_id NULL → пара по id строки)."""
    grp = dict(CATS)[cat]
    async with sm() as s, s.begin():
        for k in range(n):
            row = ItemInteraction(
                user_id=uid,
                item_id=item_id,
                category_key=cat,
                group_key=grp,
                outcome=outcome,
                **tele,
            )
            row.created_at = at + timedelta(seconds=k)
            s.add(row)


async def shop(
    sm: SM,
    uid: int,
    cat: str,
    outcome: ShopInteractionOutcome,
    *,
    at: datetime,
    n: int = 1,
    lane: str = "ADULT",
    product_id: int | None = None,
    color: str | None = None,
    **tele: Any,
) -> None:
    grp = dict(CATS)[cat]
    async with sm() as s, s.begin():
        for k in range(n):
            row = ShopInteraction(
                user_id=uid,
                product_id=product_id,
                outcome=outcome,
                lane=lane,
                category_key=cat,
                group_key=grp,
                color_family=color,
                **tele,
            )
            row.created_at = at + timedelta(seconds=k)
            s.add(row)


async def profile(
    sm: SM,
    r: Redis | None,
    uid: int,
    *,
    lane: TasteLane = TasteLane.ADULT,
    surface: str = feed_profile.SRC_DAROM,
    at: datetime | None = None,
) -> LiveProfile:
    async with sm() as s:
        return await feed_profile.live_profile(
            s, r, get_settings(), user_id=uid, lane=lane, surface=surface, now=at
        )


def score(prof: LiveProfile, cand: CandidateFeatures) -> float:
    return feed_profile.score_many(prof, [cand]).scores[cand.id]
