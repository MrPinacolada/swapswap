"""Разовая уборка дня релиза 2.0 после m20 (`scripts/darom_purge.py`, выпил Даром 25.10).

Заперты три свойства, каждое из которых стоит приватности или чужого фото: перенесённая вещь
уезжает из публичного бакета в приватный ключ Шкафа; ключ, на который ещё кто-то ссылается, не
удаляется; упавший перенос остаётся на повтор, а сухой прогон не трогает ничего.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.darom_release import DaromItemTransfer, DaromPurgeKey
from app.models.enums import BgStatus, WardrobeDisplayMode, WardrobeSourceType
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "darom_purge.py"


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("darom_purge", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def bg(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Вырезка фона — живая очередь ARQ; здесь только запоминаем, кого поставили."""
    from app.workers import enqueue

    calls: list[int] = []

    async def fake(wardrobe_item_id: int, *, delay_sec: int = 0) -> None:
        calls.append(wardrobe_item_id)

    monkeypatch.setattr(enqueue, "enqueue_bg_removal", fake)
    return calls


async def _moved(sm: SM, phone: str, src: str, item_id: int) -> int:
    """Строка Шкафа и журнал переноса так, как их оставляет m20: ключ вещи `items/…`."""
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань")
        s.add(u)
        await s.flush()
        wi = WardrobeItem(
            user_id=u.id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=src,
            bg_status=BgStatus.PENDING,
            display_mode=WardrobeDisplayMode.AUTO,
        )
        s.add(wi)
        await s.flush()
        s.add(
            DaromItemTransfer(item_id=item_id, wardrobe_item_id=wi.id, user_id=u.id, source_key=src)
        )
        return wi.id


async def _photo_key(sm: SM, wid: int) -> str:
    async with sm() as s:
        wi = await s.get(WardrobeItem, wid)
        assert wi is not None
        return wi.original_photo_key


async def _copied(sm: SM, item_id: int) -> bool:
    async with sm() as s:
        t = await s.get(DaromItemTransfer, item_id)
        assert t is not None
        return t.copied_at is not None


async def test_photo_moves_from_the_public_bucket_to_a_private_wardrobe_key(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    from app.services.storage import is_public_key

    src = "items/a1.jpg"
    mem_storage.store[src] = b"jpeg"
    wid = await _moved(sm, "+79997770001", src, item_id=101)

    out = await _script().move_photos(sm, mem_storage, apply=True)

    assert out == {"copied": 1, "marked": 0, "deleted_source": 1, "failed": 0}
    key = await _photo_key(sm, wid)
    assert key.startswith("wardrobe/") and not is_public_key(key)
    assert mem_storage.store[key] == b"jpeg"
    assert src not in mem_storage.store, "публичная копия осталась с постоянной ссылкой"
    assert await _copied(sm, 101)
    assert bg == [wid], "вырезка фона не поставлена"


async def test_late_run_requeues_cutout_the_sweep_already_failed(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    """Гейт 26.10, прод M-5: запуск позже 30 минут после m20 — свип уже перевёл вещь в FAILED.
    Вырезки нет, значит снова PENDING и в очередь; вещь с готовой вырезкой не трогаем."""
    src, done_src = "items/late.jpg", "items/done.jpg"
    mem_storage.store[src] = b"jpeg"
    mem_storage.store[done_src] = b"jpeg"
    wid = await _moved(sm, "+79997770011", src, item_id=111)
    done = await _moved(sm, "+79997770012", done_src, item_id=112)
    async with sm() as s, s.begin():
        late = await s.get(WardrobeItem, wid)
        ready = await s.get(WardrobeItem, done)
        assert late is not None and ready is not None
        late.bg_status = BgStatus.FAILED
        ready.bg_status = BgStatus.DONE
        ready.cutout_photo_key = "wardrobe/cut.png"

    await _script().move_photos(sm, mem_storage, apply=True)

    assert bg == [wid]
    async with sm() as s:
        late = await s.get(WardrobeItem, wid)
        assert late is not None and late.bg_status == BgStatus.PENDING


async def test_a_failed_copy_stays_for_the_rerun(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    """Хранилище моргнуло: строка не отмечается, Шкаф смотрит на прежний ключ, повтор доделывает."""
    src = "items/b2.jpg"
    wid = await _moved(sm, "+79997770002", src, item_id=102)
    script = _script()

    first = await script.move_photos(sm, mem_storage, apply=True)
    assert first["failed"] == 1 and first["copied"] == 0
    assert await _photo_key(sm, wid) == src
    assert not await _copied(sm, 102)

    mem_storage.store[src] = b"jpeg"
    second = await script.move_photos(sm, mem_storage, apply=True)
    assert second["copied"] == 1 and second["failed"] == 0
    assert (await _photo_key(sm, wid)).startswith("wardrobe/")


async def test_a_non_storage_url_is_only_marked(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    """Адрес `http…` (дев-сид) не копируется: строка отмечается, ключ Шкафа не трогаем."""
    src = "https://images.example/x.jpg"
    wid = await _moved(sm, "+79997770003", src, item_id=103)

    out = await _script().move_photos(sm, mem_storage, apply=True)

    assert out["marked"] == 1 and out["copied"] == 0
    assert await _photo_key(sm, wid) == src
    assert await _copied(sm, 103)
    assert bg == []


async def test_purge_keeps_what_is_still_referenced_and_drops_the_rest(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    held_by_wardrobe = "items/held.jpg"
    held_by_transfer = "items/pending.jpg"
    orphan = "chat/orphan.jpg"
    url = "https://images.example/y.jpg"
    for k in (held_by_wardrobe, held_by_transfer, orphan):
        mem_storage.store[k] = b"x"
    await _moved(sm, "+79997770004", held_by_wardrobe, item_id=104)
    async with sm() as s, s.begin():
        await s.execute(
            DaromItemTransfer.__table__.update()
            .where(DaromItemTransfer.item_id == 104)
            .values(copied_at=None)
        )
    await _moved(sm, "+79997770005", held_by_transfer, item_id=105)
    async with sm() as s, s.begin():
        s.add_all(
            [
                DaromPurgeKey(key=held_by_wardrobe, source="item"),
                DaromPurgeKey(key=held_by_transfer, source="item"),
                DaromPurgeKey(key=orphan, source="chat"),
                DaromPurgeKey(key=url, source="item"),
            ]
        )

    out = await _script().purge_keys(sm, mem_storage, apply=True)

    assert out == {"deleted": 1, "skipped_referenced": 2, "not_storage": 1, "failed": 0}
    assert orphan not in mem_storage.store
    assert held_by_wardrobe in mem_storage.store and held_by_transfer in mem_storage.store
    async with sm() as s:
        left = set((await s.scalars(select(DaromPurgeKey.key))).all())
    assert left == {held_by_wardrobe, held_by_transfer}, "занятые ключи остаются разбирать руками"


async def test_dry_run_touches_nothing(
    sm: SM, mem_storage: MemoryStorageProvider, bg: list[int]
) -> None:
    src = "items/c3.jpg"
    orphan = "avatars/9.jpg"
    mem_storage.store[src] = b"jpeg"
    mem_storage.store[orphan] = b"x"
    wid = await _moved(sm, "+79997770006", src, item_id=106)
    async with sm() as s, s.begin():
        s.add(DaromPurgeKey(key=orphan, source="avatar"))
    script = _script()

    moved = await script.move_photos(sm, mem_storage, apply=False)
    purged = await script.purge_keys(sm, mem_storage, apply=False)

    assert moved["copied"] == 1 and purged["deleted"] == 1  # счётчики «сделал бы»
    assert await _photo_key(sm, wid) == src
    assert not await _copied(sm, 106)
    assert set(mem_storage.store) == {src, orphan}
    async with sm() as s:
        assert (await s.scalars(select(DaromPurgeKey.key))).all() == [orphan]
    assert bg == []


async def test_valkey_pass_drops_only_darom_feed_keys() -> None:
    """Живые ключи Shop (`feed:profile:*`, `feed:shop:out:*`) под шаблоны не попадают."""
    from app.core.redis import redis

    await redis.set("feed:deck:42", "1")
    await redis.set("reminder:deal:7", "1")
    await redis.set("feed:profile:pop", "1")
    try:
        out = await _script().purge_valkey(apply=True)
        assert out["feed:deck:*"] == 1 and out["reminder:*"] == 1
        assert await redis.exists("feed:deck:42", "reminder:deal:7") == 0
        assert await redis.exists("feed:profile:pop") == 1
    finally:
        await redis.delete("feed:deck:42", "reminder:deal:7", "feed:profile:pop")
