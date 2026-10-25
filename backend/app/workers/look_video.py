"""Видео первого образа (SWAP 2.0, волна 1, `08-wave1-spec.md` §2.5). Медиа-очередь.

Владелец 19.10: видео 5 с 720p новеньким включено; выключатель `onboarding_video_enabled` (бэк и
воркер, проверяет воркер). Одно видео на образ входа (`_job_id` постановки). Строка расхода пишется
ДО вызова провайдера, id задачи fashn — ДО опроса: повтор ARQ продолжает опрос, а не платит второй
раз. Не вышло — `video_state='failed'`, раскрытие остаётся на фото.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

from sqlalchemy import select, update

from app.core.config import FASHN_VIDEO_CREDITS, get_settings
from app.core.db import SessionFactory
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.user import User
from app.services import consent_gate, fashn_credits
from app.services.storage import StorageProvider, storage_key
from app.services.tryon import TryOnError
from app.services.tryon_video import VideoProvider, make_video_provider

_log = logging.getLogger("swap.look_video")

FEATURE = "onboarding_video"
POLL_SEC = 3.0
BUDGET_SEC = 240.0
_JOB_KEY = "look_video:job:{look_id}"


async def run_look_video(ctx: dict[str, Any], user_id: int, look_id: int) -> None:
    await process_look_video(
        ctx["storage"], ctx.get("redis"), make_video_provider(get_settings()), user_id, look_id
    )


async def _set_state(
    user_id: int, look_id: int, *, frame_key: str | None = None, **values: Any
) -> bool:
    """`False` — строки образа уже нет (удалили, пока видео рендерилось). С `frame_key` — пишем,
    только если аккаунт жив и у образа всё ещё тот кадр, с которого делали видео (волна 7,
    security H-3): иначе «Удалить фото» или удаление аккаунта посреди рендера оставили бы видео
    её тела."""
    async with SessionFactory() as session, session.begin():
        stmt = update(Look).where(Look.id == look_id, Look.user_id == user_id)
        if frame_key is not None:
            alive = select(User.id).where(User.id == user_id, User.deleted_at.is_(None))
            stmt = stmt.where(Look.tryon_result_key == frame_key, Look.user_id.in_(alive))
        result = await session.execute(stmt.values(**values))
        return bool(getattr(result, "rowcount", 0))


def _mime_of(key: str) -> str:
    ext = key.rsplit(".", 1)[-1].lower() if "." in key else "jpg"
    return {"png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")


async def process_look_video(
    storage: StorageProvider,
    redis: Any,
    provider: VideoProvider,
    user_id: int,
    look_id: int,
    *,
    poll_sec: float = POLL_SEC,
    budget_sec: float = BUDGET_SEC,
) -> None:
    settings = get_settings()
    if not settings.onboarding_video_enabled:
        await _set_state(user_id, look_id, video_state="off")
        return
    async with SessionFactory() as session, session.begin():
        user = await session.get(User, user_id)
        look = await session.get(Look, look_id)
        if user is None or look is None or look.user_id != user_id or look.kind != "onboarding":
            return
        if look.video_state == "ready" or not look.tryon_result_key:
            return
        # Согласие — по КАДРУ, который уходит в fashn, а не по нынешней фигуре: образ входа
        # нарисован на её фото, и смена фигуры на готовую после рендера не делает кадр безличным
        # (security 19.10 M-1, тот же класс, что `look_tryon._render_permitted`).
        if look.rendered_on_preset is not True and not consent_gate.foreign_allowed(
            user, "tryon_body"
        ):
            look.video_state = "failed"
            return
        look.video_state = "rendering"
        frame_key = look.tryon_result_key

    job_key = _JOB_KEY.format(look_id=look_id)
    job = await redis.get(job_key) if redis is not None else None
    try:
        if not job:
            image = await storage.get(frame_key)
            await _record_usage(user_id, look_id)
            job = await provider.submit(image=image, mime=_mime_of(frame_key))
            if redis is not None:
                await redis.set(job_key, job, ex=86400)
        deadline = time.monotonic() + budget_sec
        while time.monotonic() < deadline:
            data = await provider.fetch(str(job))
            if data:
                key = storage_key("mp4", "tryon-video")
                await storage.put(key, data, "video/mp4")
                if not await _set_state(
                    user_id, look_id, frame_key=frame_key, video_key=key, video_state="ready"
                ):
                    # Образ удалили, фото удалили или аккаунт удалён, пока шло видео: файл не
                    # должен осиротеть с лицом и телом.
                    with contextlib.suppress(Exception):
                        await storage.delete(key)
                if redis is not None:
                    with contextlib.suppress(Exception):
                        await redis.delete(job_key)
                return
            await asyncio.sleep(poll_sec)
        _log.warning("look video user=%s look=%s: опрос не уложился", user_id, look_id)
    except TryOnError:
        _log.warning("look video user=%s look=%s: провайдер отказал", user_id, look_id)
    except Exception:  # noqa: BLE001 — сбой хранилища или сети не оставляет «rendering» навсегда
        _log.warning("look video user=%s look=%s: сбой", user_id, look_id, exc_info=True)
    await _set_state(user_id, look_id, video_state="failed")


async def _record_usage(user_id: int, look_id: int) -> None:
    settings = get_settings()
    async with SessionFactory() as session, session.begin():
        session.add(
            FeatureUsage(
                feature=FEATURE,
                user_id=user_id,
                calls=1,
                ref_id=look_id,
                provider="fashn",
                model="image-to-video",
                credits=FASHN_VIDEO_CREDITS,
                part="video",
                funding="free",
                cost_usd_micro=fashn_credits.cost_usd_micro(FASHN_VIDEO_CREDITS, settings),
            )
        )
