#!/usr/bin/env python3
"""Разовая уборка дня релиза 2.0 после миграции m20 (выпил Даром, `29-darom-removal.md` шаг 2).

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend), ПОСЛЕ старта бэка 2.0 (m20 применена):

    python scripts/darom_purge.py            # сухой прогон: только счётчики, ничего не меняет
    python scripts/darom_purge.py --apply    # выполнить

Повторный запуск безопасен: каждая строка закрывается отдельно, прерванный прогон продолжается с
того же места.

Три прохода:

1. ФОТО ПЕРЕНЕСЁННЫХ ВЕЩЕЙ (`darom_item_transfers`, `copied_at IS NULL`). m20 завела строку Шкафа
   с первым фото вещи тем же ключом `items/…`, а бакет выбирается префиксом ключа: такой ключ лежит
   в ПУБЛИЧНОМ бакете с постоянной ссылкой. Скрипт копирует объект в приватный `wardrobe/…`,
   переключает строку Шкафа на новый ключ, ставит вырезку фона в очередь и удаляет публичный
   объект, если на него больше никто не ссылается. Ключ не из хранилища (адрес `http…` у дев-сида)
   не копируется — строка просто отмечается.
2. КЛЮЧИ БЕЗ ВЛАДЕЛЬЦА (`darom_purge_keys`): фото вещей, фото из чатов, аватары, копии фото для
   постов о сделках, кадры удалённых строк Шкафа. Ключ, на который ещё ссылается Шкаф или
   неперенесённая вещь, пропускается и остаётся в таблице — разбирать руками.
3. VALKEY: колоды, сигналы и напоминания ленты Даром без срока жизни.

Пустая `darom_purge_keys` и ни одной строки переноса без `copied_at` — уборка закончена.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

# Корень проекта — в путь поиска модулей руками: в образе проект скопирован в /app без установки.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from sqlalchemy import delete, or_, select, update  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.darom_release import DaromItemTransfer, DaromPurgeKey  # noqa: E402
from app.models.enums import BgStatus  # noqa: E402
from app.models.wardrobe_item import WardrobeItem  # noqa: E402
from app.services.storage import StorageProvider, make_storage, storage_key  # noqa: E402

#: Ключи Valkey ленты Даром (`services/feed_deck.py`, `feed_ranking.py`, `feed_signal_service.py`,
#: `deal_service.py` до 25.10). Живые ключи Shop (`feed:profile:pop`, `feed:coec:baseline`,
#: `feed:shop:out:*`, `feed:log:meta:*`) под эти шаблоны не попадают.
VALKEY_PATTERNS = (
    "feed:deck:*",
    "feed:served:*",
    "feed:affinity:*",
    "feed:sess:*",
    "feed:impressions:*",
    "feed:signals:*",
    "feed:sig:dedup:*",
    "report:*",
    "reminder:*",
)
_BATCH = 200


def _is_storage_key(key: str) -> bool:
    return "://" not in key


async def _referenced(session: AsyncSession, key: str) -> bool:
    """На ключ ещё ссылается строка Шкафа или неперенесённая вещь (дев-сид раздаёт одни и те же
    кадры многим вещам; на проде ключи уникальны, но удалять чужое фото проверкой дешевле)."""
    held = await session.scalar(
        select(WardrobeItem.id)
        .where(or_(WardrobeItem.original_photo_key == key, WardrobeItem.cutout_photo_key == key))
        .limit(1)
    )
    if held is not None:
        return True
    pending = await session.scalar(
        select(DaromItemTransfer.item_id)
        .where(DaromItemTransfer.source_key == key, DaromItemTransfer.copied_at.is_(None))
        .limit(1)
    )
    return pending is not None


async def move_photos(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, apply: bool
) -> dict[str, int]:
    """Проход 1: первое фото перенесённой вещи → приватный бакет Шкафа."""
    from app.workers.enqueue import enqueue_bg_removal

    out = {"copied": 0, "marked": 0, "deleted_source": 0, "failed": 0}
    async with sm() as session:
        rows = (
            await session.execute(
                select(DaromItemTransfer).where(DaromItemTransfer.copied_at.is_(None))
            )
        ).scalars()
        todo = [(t.item_id, t.wardrobe_item_id, t.source_key) for t in rows]
    for item_id, wardrobe_id, src in todo:
        if not apply:
            out["copied" if _is_storage_key(src) else "marked"] += 1
            continue
        try:
            dst: str | None = None
            if _is_storage_key(src):
                ext = src.rsplit(".", 1)[-1] if "." in src.rsplit("/", 1)[-1] else "jpg"
                dst = storage_key(ext, "wardrobe")
                await storage.copy(src, dst)
            async with sm() as session, session.begin():
                pending_bg = False
                if dst is not None:
                    wi = await session.get(WardrobeItem, wardrobe_id, with_for_update=True)
                    if wi is not None:
                        if wi.original_photo_key == src:
                            wi.original_photo_key = dst
                        if wi.cutout_photo_key == src:
                            wi.cutout_photo_key = dst
                        # Вырезки нет — в очередь. И из FAILED тоже (гейт 26.10, прод M-5): через
                        # 30 минут после m20 свип зависших (`sweep_stuck_wardrobe_bg`) переводит
                        # PENDING в FAILED, и запуск позже оставлял вещи без вырезки, а ручной
                        # «Повторить» стоил бы ей платной попытки.
                        pending_bg = wi.cutout_photo_key is None and wi.bg_status in (
                            BgStatus.PENDING,
                            BgStatus.FAILED,
                        )
                        if pending_bg:
                            wi.bg_status = BgStatus.PENDING  # и `updated_at` — свип не тронет
                await session.execute(
                    update(DaromItemTransfer)
                    .where(DaromItemTransfer.item_id == item_id)
                    .values(copied_at=datetime.now(UTC))
                )
            if dst is None:
                out["marked"] += 1
                continue
            out["copied"] += 1
            if pending_bg:
                await enqueue_bg_removal(wardrobe_id)
            async with sm() as session:
                if not await _referenced(session, src):
                    await storage.delete(src)
                    out["deleted_source"] += 1
        except Exception as exc:  # noqa: BLE001 — разовый скрипт: считаем и идём дальше
            out["failed"] += 1
            print(f"  перенос вещи {item_id}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return out


async def purge_keys(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, *, apply: bool
) -> dict[str, int]:
    """Проход 2: ключи без владельца."""
    out = {"deleted": 0, "skipped_referenced": 0, "not_storage": 0, "failed": 0}
    skipped: set[str] = set()
    while True:
        async with sm() as session:
            q = select(DaromPurgeKey.key).order_by(DaromPurgeKey.key).limit(_BATCH)
            if skipped:
                q = q.where(DaromPurgeKey.key.not_in(skipped))
            keys = list((await session.scalars(q)).all())
        if not keys:
            break
        for key in keys:
            try:
                async with sm() as session:
                    held = _is_storage_key(key) and await _referenced(session, key)
                if held:
                    out["skipped_referenced"] += 1
                    skipped.add(key)
                    continue
                if not _is_storage_key(key):
                    out["not_storage"] += 1
                else:
                    out["deleted"] += 1
                if apply:
                    if _is_storage_key(key):
                        await storage.delete(key)
                    async with sm() as session, session.begin():
                        await session.execute(delete(DaromPurgeKey).where(DaromPurgeKey.key == key))
                else:
                    skipped.add(key)  # сухой прогон: не удаляем строку, но и не ходим по кругу
            except Exception as exc:  # noqa: BLE001 — разовый скрипт: считаем и идём дальше
                out["failed"] += 1
                skipped.add(key)
                print(f"  ключ {key}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return out


async def purge_valkey(*, apply: bool) -> dict[str, int]:
    """Проход 3: ключи ленты Даром в Valkey."""
    from app.core.redis import redis

    out: dict[str, int] = {}
    for pattern in VALKEY_PATTERNS:
        n = 0
        batch: list[str] = []
        async for key in redis.scan_iter(match=pattern, count=500):
            n += 1
            if apply:
                batch.append(key)
                if len(batch) >= 500:
                    await redis.delete(*batch)
                    batch = []
        if apply and batch:
            await redis.delete(*batch)
        out[pattern] = n
    return out


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--apply", action="store_true", help="выполнить (без флага — сухой прогон)")
    args = parser.parse_args()

    from app.core.db import SessionFactory

    storage = make_storage(get_settings())
    mode = "ВЫПОЛНЕНИЕ" if args.apply else "сухой прогон (--apply, чтобы выполнить)"
    print(f"Уборка Даром после m20 · {mode}")
    photos = await move_photos(SessionFactory, storage, apply=args.apply)
    print(f"1. фото перенесённых вещей: {photos}")
    keys = await purge_keys(SessionFactory, storage, apply=args.apply)
    print(f"2. ключи без владельца: {keys}")
    valkey = await purge_valkey(apply=args.apply)
    print(f"3. Valkey: {valkey}")
    async with SessionFactory() as session:
        left_moves = await session.scalar(
            select(DaromItemTransfer.item_id).where(DaromItemTransfer.copied_at.is_(None)).limit(1)
        )
        left_keys = await session.scalar(select(DaromPurgeKey.key).limit(1))
    done = left_moves is None and left_keys is None
    print("готово" if done else "осталось: см. таблицы darom_item_transfers и darom_purge_keys")
    return 0 if done or not args.apply else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
