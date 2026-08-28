"""Бэкфилл visual_attrs (§12.2): выборка, маркер пустого блока, wardrobe-снапшот, --estimate.

Провайдер всегда фейковый — живых вызовов из тестов не бывает; фейк ЗАПИСЫВАЕТ каждый вызов,
так что «не позвал» проверяется прямо, а не косвенно.
"""

from __future__ import annotations

import base64
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.category import Category
from app.models.enums import BgStatus, ItemStatus, WardrobeSourceType
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.scripts.backfill_visual_attrs import run_backfill
from app.services.storage import MemoryStorageProvider

_ATTRS = {"color_primary": "BLUE", "style_tags": ["CASUAL"], "attrs_confidence": 0.9}


class FakeCall:
    """Фейк attrs-вызова: пишет каждый (image_b64, mime), отдаёт заготовленный блок."""

    def __init__(self, result: dict[str, Any] | None = None) -> None:
        self.result = _ATTRS if result is None else result
        self.calls: list[tuple[str, str]] = []

    async def __call__(
        self, settings: Settings, image_b64: str, mime: str
    ) -> dict[str, Any] | None:
        self.calls.append((image_b64, mime))
        return self.result


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS", name="Верх", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    *,
    photos: list[str],
    status: ItemStatus = ItemStatus.ACTIVE,
    meta: dict[str, Any] | None = None,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner,
            category_id=cid,
            photos=photos,
            title="Вещь",
            status=status,
            moderation_meta=meta,
        )
        s.add(item)
        await s.flush()
        return item.id


async def _meta(sm: async_sessionmaker[AsyncSession], item_id: int) -> dict[str, Any] | None:
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        return item.moderation_meta


async def test_selection_skips_attributed_and_dead_and_urls(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Кандидат — только живая вещь без блока; с блоком (любым), не-живая и URL-фото не зовутся."""
    owner = await _user(sm, "+79990000001")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    storage.store["items/b.jpg"] = b"jpeg-b"

    candidate = await _item(sm, owner, cid, photos=["items/a.jpg"])
    has_attrs = await _item(
        sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {"color_primary": "RED"}}
    )
    has_marker = await _item(sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {}})
    dead = await _item(sm, owner, cid, photos=["items/a.jpg"], status=ItemStatus.HANDED_OVER)
    url_seed = await _item(sm, owner, cid, photos=["https://images.unsplash.com/x?w=900"])
    # best_tryon_photo_index из меты выбирает кадр — уходит второй, не обложка
    # (id не нужен — проверяем по байтам кадра, дошедшим до фейка).
    await _item(
        sm, owner, cid,
        photos=["items/a.jpg", "items/b.jpg"],
        meta={"best_tryon_photo_index": 1},
    )

    fake = FakeCall()
    summary = await run_backfill(sm, storage, get_settings(), sleep_sec=0, call=fake)

    assert summary.candidates == 3  # candidate + url_seed + best_frame
    assert summary.processed == 2 and summary.skipped_url == 1 and summary.errors == 0
    assert len(fake.calls) == 2
    sent = {img for img, _ in fake.calls}
    assert base64.b64encode(b"jpeg-b").decode() in sent  # best_frame ушёл кадром 1
    assert (await _meta(sm, candidate) or {})["visual_attrs"]["color_primary"] == "BLUE"
    # Непрошеные не тронуты байт-в-байт.
    assert (await _meta(sm, has_attrs) or {})["visual_attrs"] == {"color_primary": "RED"}
    assert (await _meta(sm, has_marker) or {})["visual_attrs"] == {}
    assert await _meta(sm, dead) is None
    assert await _meta(sm, url_seed) is None  # URL-скип НЕ помечается — прод-класса он не касается


async def test_empty_marker_written_and_blocks_second_call(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Модель промолчала → маркер `{}` в мете; второй прогон денег уже не жжёт."""
    owner = await _user(sm, "+79990000002")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])

    silent = FakeCall(result={})
    first = await run_backfill(sm, storage, get_settings(), sleep_sec=0, call=silent)
    assert first.processed == 1 and first.empty == 1
    assert (await _meta(sm, item_id) or {})["visual_attrs"] == {}

    second_fake = FakeCall()
    second = await run_backfill(sm, storage, get_settings(), sleep_sec=0, call=second_fake)
    assert second.candidates == 0 and second.processed == 0
    assert second_fake.calls == []  # маркер погасил повторный платный вызов


async def test_wardrobe_feed_copy_filled_own_untouched(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """SQL-проход: FEED-копия с NULL получает снапшот блока; OWN-вещь не трогается (D-126)."""
    owner = await _user(sm, "+79990000003")
    keeper = await _user(sm, "+79990000004")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])

    async with sm() as s, s.begin():
        feed_copy = WardrobeItem(
            user_id=keeper,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=item_id,
            original_photo_key="wardrobe/f.jpg",
            bg_status=BgStatus.PENDING,
        )
        own = WardrobeItem(
            user_id=keeper,
            source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/o.jpg",
            bg_status=BgStatus.PENDING,
        )
        s.add_all([feed_copy, own])
        await s.flush()
        feed_id, own_id = feed_copy.id, own.id

    summary = await run_backfill(sm, storage, get_settings(), sleep_sec=0, call=FakeCall())
    assert summary.processed == 1 and summary.wardrobe_updated == 1

    async with sm() as s:
        feed_row = await s.get(WardrobeItem, feed_id)
        own_row = await s.get(WardrobeItem, own_id)
        assert feed_row is not None and own_row is not None
        # Снапшот прошёл через parse_visual_attrs: незаполненные оси добиты None, блок валиден.
        assert feed_row.visual_attrs is not None
        assert feed_row.visual_attrs["color_primary"] == "BLUE"
        assert feed_row.visual_attrs["style_tags"] == ["CASUAL"]
        assert own_row.visual_attrs is None


async def test_wardrobe_marker_stays_null(sm: async_sessionmaker[AsyncSession]) -> None:
    """Пустой блок-маркер в мете НЕ протекает в wardrobe — там остаётся NULL (как add_feed_item)."""
    owner = await _user(sm, "+79990000005")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {}})
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=owner,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=item_id,
            original_photo_key="wardrobe/f.jpg",
            bg_status=BgStatus.PENDING,
        )
        s.add(wi)
        await s.flush()
        wi_id = wi.id

    summary = await run_backfill(sm, storage, get_settings(), sleep_sec=0, call=FakeCall())
    assert summary.wardrobe_updated == 0
    async with sm() as s:
        row = await s.get(WardrobeItem, wi_id)
        assert row is not None and row.visual_attrs is None


async def test_estimate_counts_without_calls_or_writes(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """--estimate: считает и оценивает цену, но не зовёт провайдера и ничего не пишет."""
    owner = await _user(sm, "+79990000006")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])

    fake = FakeCall()
    summary = await run_backfill(sm, storage, get_settings(), estimate=True, call=fake)

    assert summary.candidates == 1
    assert summary.est_cost_usd > 0
    assert fake.calls == []  # ни одного вызова провайдера
    assert summary.processed == 0
    assert await _meta(sm, item_id) is None  # и ни одной записи
