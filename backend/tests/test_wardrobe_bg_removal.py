"""D-66: background-removal worker — stub no-op, real cutout, failure fallback, idempotency."""

from __future__ import annotations

import asyncio
import io

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import BgStatus, WardrobeSourceType
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.bg_removal import StubBgRemovalProvider
from app.services.storage import MemoryStorageProvider
from app.workers import wardrobe


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="moscow")
        s.add(u)
        await s.flush()
        return u.id


async def _pending_item(
    sm: async_sessionmaker[AsyncSession], storage: MemoryStorageProvider, user_id: int
) -> int:
    key = "wardrobe/original.jpg"
    await storage.put(key, b"jpeg-bytes", "image/jpeg")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=key,
            bg_status=BgStatus.PENDING,
        )
        s.add(wi)
        await s.flush()
        return wi.id


class _FakeCutoutProvider:
    async def remove_background(self, *, image: bytes) -> bytes:
        return b"cutout-png"


class _BoomProvider:
    async def remove_background(self, *, image: bytes) -> bytes:
        raise RuntimeError("model exploded")


async def test_stub_reuses_original_and_marks_done(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331000")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, StubBgRemovalProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    # stub → no cutout produced → reuse the original as the cutout.
    assert item.cutout_photo_key == item.original_photo_key


async def test_real_provider_stores_cutout(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331001")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _FakeCutoutProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert item.cutout_photo_key is not None
    assert item.cutout_photo_key != item.original_photo_key
    assert item.cutout_photo_key.startswith("wardrobe/")
    assert await mem_storage.get(item.cutout_photo_key) == b"cutout-png"


async def test_failure_marks_failed_without_consuming_retry(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331002")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _BoomProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.FAILED
    assert item.cutout_photo_key is None
    assert item.bg_retry_count == 0  # an auto-failure never eats a manual retry


async def test_idempotent_skips_non_pending(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331003")
    wid = await _pending_item(sm, mem_storage, uid)

    # First run → DONE with the stub (cutout == original).
    await wardrobe.process_bg_removal(sm, StubBgRemovalProvider(), mem_storage, wid)
    # A re-run with a real provider must NOT re-process (already DONE).
    await wardrobe.process_bg_removal(sm, _FakeCutoutProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.cutout_photo_key == item.original_photo_key  # unchanged by the second run


async def test_onnx_provider_produces_rgba_cutout() -> None:
    """The real self-host path: onnxruntime + the vendored u2netp model → a valid RGBA PNG of the
    (downscaled) original size. Guards the preprocessing/compositing, not mask quality."""
    from app.services.bg_removal import _MODELS_DIR, OnnxU2NetBgRemovalProvider

    model = _MODELS_DIR / "u2netp.onnx"
    if not model.exists():  # vendored blob absent (e.g. shallow checkout) → nothing to verify
        pytest.skip("u2netp.onnx not vendored in this checkout")

    src = io.BytesIO()
    Image.new("RGB", (240, 180), (200, 120, 90)).save(src, format="JPEG")
    provider = OnnxU2NetBgRemovalProvider(str(model), 512)

    out = await provider.remove_background(image=src.getvalue())

    assert out is not None
    with Image.open(io.BytesIO(out)) as res:
        assert res.mode == "RGBA"
        assert res.size == (240, 180)


class _HangingProvider:
    """Вырезка, которая «зависла» — прод-инцидент 2026-08-16 (134с вместо 1-2с)."""

    async def remove_background(self, *, image: bytes) -> bytes:
        await asyncio.sleep(30)
        return b"never"


async def test_timeout_marks_failed_and_frees_the_queue(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Настройка bg_removal_timeout_sec была объявлена и НИГДЕ не применялась: патологически
    медленная вырезка держала семафор и оставляла юзера с вечным шимером. Теперь она падает
    в FAILED — интерфейс честно показывает оригинал и даёт «повторить»."""
    uid = await _user(sm, "+79993331010")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _HangingProvider(), mem_storage, wid, timeout_sec=1)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.FAILED
    assert item.cutout_photo_key is None  # оригинал остаётся тем, что видит юзер
