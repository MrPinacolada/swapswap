"""Кэш промежуточных кадров цепочки примерки (SWAP 2.0, волна 0, §2.4).

Кадр «тело + первые k вещей» лежит в приватном `tryon-cache/` и строкой в `render_cache`. Новый
образ стартует с самого длинного совпавшего префикса и не платит за него — без этого Basic 399 ₽
не сходится (05-subscription §3: 1,0 вызова на новый образ превращается в 2–3).

Кадры — производные фото тела, то есть ПД. Отсюда правила очистки:
- смена фото тела, отзыв трансграничного согласия, удаление аккаунта — строки удаляются в
  транзакции вызывающего, объекты — после commit (`drop_objects`); что не удалилось, добирает
  свип сирот;
- свип давности: строка без попаданий дольше `STALE_DAYS` — вон вместе с объектом.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.new_accent import RenderCache
from app.models.user import User
from app.services.storage import StorageProvider, storage_key

_log = logging.getLogger(__name__)

PREFIX = "tryon-cache"


class _NotAllowed(Exception):
    """Согласия на кадр тела больше нет — строку не вставляем, свой объект удаляем."""


#: Без попаданий столько дней — кадр удаляется (privacy: срок кэша — 14 дней, текст за владельцем).
STALE_DAYS = 14
#: Сирота в бакете без строки — после суток: защита от гонки «объект залит, строка ещё нет».
ORPHAN_GRACE_HOURS = 24


def prefix_key(steps: Sequence[tuple[int, str, str]]) -> str:
    """sha256 упорядоченного списка шагов `(wardrobe_item_id, garment_key, fashn_category)`.

    Ключ файла вещи неизменяем (новый файл — новый ключ), поэтому байты вещей читать не нужно.
    Категория входит в ключ: та же вещь в другом слоте (верх → платье) даёт другой кадр.
    """
    raw = "|".join(f"{i}:{k}:{c}" for i, k, c in steps)
    return hashlib.sha256(raw.encode()).hexdigest()


def body_hash(data: bytes) -> str:
    """sha256 байтов фото тела. Стабильный идентификатор конкретного фото — в логи только [:8]."""
    return hashlib.sha256(data).hexdigest()


async def purge_user(session: AsyncSession, user_id: int) -> list[str]:
    """Удалить строки кэша человека в открытой транзакции; вернуть ключи объектов."""
    keys = list(
        await session.scalars(select(RenderCache.s3_key).where(RenderCache.user_id == user_id))
    )
    await session.execute(delete(RenderCache).where(RenderCache.user_id == user_id))
    return keys


async def drop_objects(storage: StorageProvider, keys: Iterable[str]) -> None:
    """Best-effort удаление объектов после commit: что не удалилось, добирает свип сирот."""
    for key in keys:
        with contextlib.suppress(Exception):
            await storage.delete(key)


async def sweep(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Ночной свип: строки без попаданий дольше `STALE_DAYS` и сироты в `tryon-cache/`."""
    now = now or datetime.now(UTC)
    async with sm() as session, session.begin():
        stale = list(
            await session.scalars(
                delete(RenderCache)
                .where(RenderCache.last_hit_at < now - timedelta(days=STALE_DAYS))
                .returning(RenderCache.s3_key)
            )
        )
    await drop_objects(storage, stale)
    orphans = 0
    try:
        listed = await storage.list_keys(f"{PREFIX}/")
    except Exception:  # noqa: BLE001 — хранилище не отдало список; следующей ночью повторим
        _log.warning("render_cache: list_keys failed, orphan sweep skipped")
        listed = []
    if listed:
        async with sm() as session:
            known = set(await session.scalars(select(RenderCache.s3_key)))
        cutoff = now - timedelta(hours=ORPHAN_GRACE_HOURS)
        doomed = [
            key
            for key, modified in listed
            if key not in known and (modified is None or modified < cutoff)
        ]
        await drop_objects(storage, doomed)
        orphans = len(doomed)
    return {"stale": len(stale), "orphans": orphans}


async def lookup(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    user_id: int,
    body: str,
    model_id: str,
    mode: str,
    prefix_keys: Sequence[str],
) -> tuple[int, bytes] | None:
    """Самый длинный закэшированный префикс цепочки: `(шагов, кадр)` или `None`.

    Объект пропал из бакета (свип, ручная чистка) — строка удаляется, и это промах: цепочка идёт
    целиком, а не падает. Попадание обновляет `last_hit_at` — свип давности его не тронет.
    """
    if not prefix_keys:
        return None
    async with sm() as session:
        row = (
            await session.execute(
                select(RenderCache.id, RenderCache.steps, RenderCache.s3_key)
                .where(
                    RenderCache.user_id == user_id,
                    RenderCache.body_hash == body,
                    RenderCache.model_id == model_id,
                    RenderCache.generation_mode == mode,
                    RenderCache.prefix_key.in_(list(prefix_keys)),
                )
                .order_by(RenderCache.steps.desc())
                .limit(1)
            )
        ).first()
    if row is None:
        return None
    row_id, steps, key = row
    try:
        frame = await storage.get(key)
    except Exception:  # noqa: BLE001 — объекта нет: промах, строку убираем
        async with sm() as session, session.begin():
            await session.execute(delete(RenderCache).where(RenderCache.id == row_id))
        return None
    async with sm() as session, session.begin():
        await session.execute(
            update(RenderCache).where(RenderCache.id == row_id).values(last_hit_at=func.now())
        )
    return int(steps), frame


async def store(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    user_id: int,
    body: str,
    model_id: str,
    mode: str,
    prefix: str,
    item_ids: Sequence[int],
    frame: bytes,
    ext: str,
    content_type: str,
    own_photo: bool,
    body_key: str | None = None,
) -> None:
    """Сохранить кадр шага: сначала объект, потом строка (`ON CONFLICT DO NOTHING`). Строка не
    встала — параллельная цепочка успела раньше: свой объект удаляем сразу, а не ждём свипа
    сирот, потому что это ПД (architect 19.10). Ошибки — в лог: кэш цепочку не роняет."""
    key = storage_key(ext, PREFIX)
    try:
        await storage.put(key, frame, content_type)
        async with sm() as session, session.begin():
            if own_photo:
                # Подпись волны 0 (security L-2): согласие перечитываем В транзакции вставки под
                # FOR SHARE — отзыв, удаление аккаунта или смена фото, закоммиченные между
                # проверкой воркера и вставкой, иначе оставляли бы кадр тела до свипа. Смена фото
                # ловится сверкой выбранной фигуры с телом прогона (`body_key`).
                row = (
                    await session.execute(
                        select(User.trans_border_consent, User.deleted_at, User.tryon_model_key)
                        .where(User.id == user_id)
                        .with_for_update(read=True)
                    )
                ).first()
                if row is None or not row[0] or row[1] is not None:
                    raise _NotAllowed
                if body_key is not None and row[2] != body_key:
                    raise _NotAllowed
            inserted = await session.scalar(
                pg_insert(RenderCache)
                .values(
                    user_id=user_id,
                    body_hash=body,
                    model_id=model_id,
                    generation_mode=mode,
                    prefix_key=prefix,
                    item_ids=list(item_ids),
                    steps=len(item_ids),
                    s3_key=key,
                    bytes=len(frame),
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        "user_id",
                        "body_hash",
                        "model_id",
                        "generation_mode",
                        "prefix_key",
                    ]
                )
                .returning(RenderCache.id)
            )
    except _NotAllowed:
        await drop_objects(storage, [key])
        return
    except Exception:  # noqa: BLE001
        _log.warning("render_cache: store failed user=%s body=%s", user_id, body[:8])
        await drop_objects(storage, [key])
        return
    if inserted is None:
        await drop_objects(storage, [key])


async def cached_prefixes(session: AsyncSession, user_id: int) -> frozenset[tuple[int, ...]]:
    """Все закэшированные префиксы человека id-шками — подборщику для вторичного ключа."""
    rows = await session.scalars(select(RenderCache.item_ids).where(RenderCache.user_id == user_id))
    return frozenset(tuple(int(i) for i in ids) for ids in rows if ids)
