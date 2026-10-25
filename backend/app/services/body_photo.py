"""Своё фото тела как модель примерки (§3.3; SWAP 2.0, волна 1 §2.3).

Вынесено из `api/wardrobe.py` без смены поведения (architect 19.10): той же дорогой фото
тела приходит со Шкафа (`POST /wardrobe/model/photo`) и из онбординга 2.0
(`POST /onboarding/photo`, после проверки).

⚠️ Это ПД другого класса, чем аватар: снимок в полный рост, человек узнаваем целиком. Поэтому
приватный бакет, EXIF/GPS-strip и собственный префикс `tryon-model/`, а не `tryon-src/`: тот
подчищается ретеншн-свипом через сутки, и выбранная модель исчезала бы каждый день.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import UploadFile
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.look import Look
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import model_presets, render_cache
from app.services.images import process_image_async, read_upload_capped
from app.services.storage import StorageProvider, storage_key

MODEL_PREFIX = "tryon-model"


async def read_photo(photo: UploadFile, settings: Settings) -> tuple[bytes, str, str]:
    """Прочитать загрузку с потолком и обработать: ресайз + EXIF/GPS-strip. → (байты, тип, ext)."""
    raw = await read_upload_capped(photo, settings.max_photo_bytes)
    if not raw or len(raw) > settings.max_photo_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    return await process_image_async(raw, settings.image_max_dimension)


async def put_model_photo(
    storage: StorageProvider, data: bytes, content_type: str, ext: str
) -> str:
    key = storage_key(ext, MODEL_PREFIX)
    await storage.put(key, data, content_type)
    return key


async def adopt_model(
    session: AsyncSession, *, user: User, key: str
) -> tuple[str | None, list[str]]:
    """Сделать `key` моделью человека в открытой транзакции. → (прежний ключ, кадры кэша к
    удалению). Вызывающий коммитит и потом зовёт `after_switch`: файлы живут вне транзакции."""
    old = user.tryon_model_key
    user.tryon_model_key = key
    return old, await purge_frames_of(session, user.id, old)


async def after_switch(storage: StorageProvider, old: str | None, stale_frames: list[str]) -> None:
    """После commit: убрать кадры кэша прежнего своего фото и само прежнее фото. Сегодняшние
    кадры образов не сбрасываем (D-123)."""
    await render_cache.drop_objects(storage, stale_frames)
    await drop_own_photo(storage, old)


async def purge_frames_of(session: AsyncSession, user_id: int, old_key: str | None) -> list[str]:
    """SWAP 2.0, волна 0 (§2.4): прежнее СВОЁ фото уходит — уходят и кадры кэша цепочки,
    нарисованные на нём (производные фото тела, ПД). Кадры на готовой фигуре — наш сток, их не
    трогаем: вернувшись к той же фигуре, человек снова попадёт в кэш."""
    if not old_key or model_presets.is_preset_key(old_key):
        return []
    return await render_cache.purge_user(session, user_id)


async def drop_own_photo(storage: StorageProvider, key: str | None) -> None:
    """Убрать прежнее СВОЁ фото. Готовые фигуры не трогаем — они общие. Best-effort: не удалилось
    — не повод валить запрос, объект подберёт ретеншн."""
    if not key or model_presets.is_preset_key(key):
        return
    with contextlib.suppress(Exception):
        await storage.delete(key)


async def forget_own(session: AsyncSession, *, user: User) -> tuple[str | None, list[str]]:
    """«Удалить моё фото» (волна 3, 5.7, legal 20.10), в открытой транзакции. Фигура возвращается
    к готовой по размеру верха (размера нет — не выбрана, образ дня возьмёт среднюю); кадры кэша
    цепочки на её фото, кадры и видео образов, нарисованные не на готовой фигуре, и одиночные
    примерки уходят — на них её тело. Образы остаются, без кадра. → (прежний ключ, объекты к
    удалению после commit)."""
    old: str | None = user.tryon_model_key
    objects: list[str] = []
    if old and not model_presets.is_preset_key(old):
        user.tryon_model_key = model_presets.for_size(user.size_top)
        objects = await purge_frames_of(session, user.id, old)
    else:
        # Фигура уже готовая, а кадры, нарисованные раньше на её фото, живы: «Удалить моё фото»
        # стирает и их (гейт tester 21.10, L-7; legal 20.10 — на них её тело).
        old = None
    frames = [
        str(k)
        for k in await session.scalars(
            select(Look.tryon_result_key).where(
                Look.user_id == user.id,
                Look.tryon_result_key.is_not(None),
                Look.rendered_on_preset.is_not(True),
            )
        )
    ]
    if frames:
        await session.execute(
            update(Look)
            .where(Look.user_id == user.id, Look.tryon_result_key.in_(frames))
            .values(tryon_result_key=None, render_state=None)
        )
    # Волна 7 (security H-3): видео образов, нарисованных на её фото, — то же тело.
    videos = [
        str(k)
        for k in await session.scalars(
            select(Look.video_key).where(
                Look.user_id == user.id,
                Look.video_key.is_not(None),
                Look.rendered_on_preset.is_not(True),
            )
        )
    ]
    if videos:
        await session.execute(
            update(Look)
            .where(Look.user_id == user.id, Look.video_key.in_(videos))
            .values(video_key=None, video_state=None)
        )
    # Одиночные примерки — все: у строки не записано, на её фото она или на готовой фигуре, а
    # оставить её тело дороже, чем перемерить на готовой фигуре.
    singles = [
        str(k)
        for k in await session.scalars(
            select(TryOnResult.result_key).where(TryOnResult.user_id == user.id)
        )
    ]
    await session.execute(delete(TryOnResult).where(TryOnResult.user_id == user.id))
    return old, list(dict.fromkeys([*objects, *frames, *videos, *singles]))


#: Временный префикс снимков, не прошедших проверку (тикет «Всё равно использовать», 10 минут).
CHECK_PREFIX = "tryon-check"
CHECK_MAX_AGE = timedelta(minutes=15)


async def sweep_check_photos(storage: StorageProvider, *, now: datetime | None = None) -> int:
    """Ретеншн (волна 1, §2.3): отклонённые снимки тела живут не дольше 15 минут (тикет на них —
    10 минут). Крон каждые 15 минут, а не суточный ретеншн: иначе снимок лежал бы до 25 часов
    (security 19.10 L-5)."""
    now = now or datetime.now(UTC)
    try:
        listed = await storage.list_keys(f"{CHECK_PREFIX}/")
    except Exception:  # noqa: BLE001 — хранилище не отдало список; следующий проход повторит
        return 0
    doomed = [k for k, modified in listed if modified is None or modified < now - CHECK_MAX_AGE]
    for key in doomed:
        with contextlib.suppress(Exception):
            await storage.delete(key)
    return len(doomed)


async def run_check_photo_sweep(ctx: dict[str, Any]) -> int:
    """Крон воркера: `sweep_check_photos` каждые 15 минут."""
    return await sweep_check_photos(ctx["storage"])
