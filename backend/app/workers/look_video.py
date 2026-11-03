"""Видео образа (SWAP 2.0). Медиа-очередь.

- Образ входа (волна 1, `08-wave1-spec.md` §2.5): владелец 19.10 — видео 5 с 720p новеньким,
  выключатель `onboarding_video_enabled`, расход `funding='free'`.
- Образ недели (владелец 26.10: «так же, как видео на онбординге»): по готовому кадру субботнего
  образа у тарифов с видео (`LIMITS.video_per_period`), выключатель `week_video_enabled`, расход
  `funding='budget'` с тарифом и сроком — его видят «Бюджеты» и счётчик `video_left`.

Одно видео на образ (`_job_id` постановки). Строка расхода пишется ДО вызова провайдера, id задачи
fashn — ДО опроса: повтор ARQ продолжает опрос, а не платит второй раз. Не вышло —
`video_state='failed'`, кадр остаётся фото. Готово — событие `look:video_ready` в сокет.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import FASHN_VIDEO_CREDITS, get_settings
from app.core.db import SessionFactory
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.user import User
from app.services import consent_gate, entitlements, fashn_credits
from app.services.storage import StorageProvider, storage_key
from app.services.tryon import TryOnError
from app.services.tryon_video import VideoProvider, make_video_provider
from app.services.video_compress import shrink_mp4
from app.ws.manager import manager

_log = logging.getLogger("swap.look_video")

FEATURE = "onboarding_video"
WEEK_FEATURE = "week_video"
#: Виды образов, у которых бывает видео.
_KINDS = ("onboarding", "week")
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
    async with SessionFactory() as session, session.begin():
        user = await session.get(User, user_id)
        look = await session.get(Look, look_id)
        if user is None or look is None or look.user_id != user_id or look.kind not in _KINDS:
            return
        week = look.kind == "week"
        if not (settings.week_video_enabled if week else settings.onboarding_video_enabled):
            look.video_state = "off"
            return
        if look.video_state == "ready" or not look.tryon_result_key:
            return
        # Видео недели — из лимита тарифа; перепроверка здесь, а не только при постановке: срок
        # мог кончиться, пока задача ждала в очереди.
        funding: tuple[str, str] | None = None
        if week:
            funding = await week_video_funding(session, user)
            if funding is None:
                look.video_state = "off"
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
            await _record_usage(user_id, look_id, funding)
            job = await provider.submit(image=image, mime=_mime_of(frame_key))
            if redis is not None:
                await redis.set(job_key, job, ex=86400)
        deadline = time.monotonic() + budget_sec
        while time.monotonic() < deadline:
            data = await provider.fetch(str(job))
            if data:
                # 18 Мбит/с от fashn на мобильной сети не успевали начаться (03.11): пережимаем.
                data = await shrink_mp4(data)
                key = storage_key("mp4", "tryon-video")
                await storage.put(key, data, "video/mp4")
                if not await _set_state(
                    user_id, look_id, frame_key=frame_key, video_key=key, video_state="ready"
                ):
                    # Образ удалили, фото удалили или аккаунт удалён, пока шло видео: файл не
                    # должен осиротеть с лицом и телом.
                    with contextlib.suppress(Exception):
                        await storage.delete(key)
                else:
                    # «Сегодня» перечитывает образ: видео недели приходит позже кадра.
                    with contextlib.suppress(Exception):
                        await manager.send_to_user(
                            user_id, {"type": "look:video_ready", "look_id": look_id}
                        )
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


async def week_video_funding(session: AsyncSession, user: User) -> tuple[str, str] | None:
    """(тариф, ключ срока), если видео недели ей сейчас положено: тариф с видео и лимит срока не
    выбран. Счёт — по строкам расхода `part='video'` за срок, тот же, что у `video_left`."""
    state = await entitlements.plan_of(session, user.id)
    limit = entitlements.LIMITS[state.plan].video_per_period
    if not limit or state.period_start is None or state.period_end is None:
        return None
    used = await session.scalar(
        select(func.count()).where(
            FeatureUsage.user_id == user.id,
            FeatureUsage.part == "video",
            FeatureUsage.created_at >= state.period_start,
            FeatureUsage.created_at < state.period_end,
        )
    )
    if int(used or 0) >= limit:
        return None
    key = entitlements.period_key(
        state, "video", registered_at=user.created_at, now=datetime.now(UTC)
    )
    return state.plan, key


async def _record_usage(user_id: int, look_id: int, funding: tuple[str, str] | None) -> None:
    """`funding` — (тариф, срок) у видео недели; `None` — видео входа, бесплатное."""
    settings = get_settings()
    async with SessionFactory() as session, session.begin():
        session.add(
            FeatureUsage(
                feature=WEEK_FEATURE if funding else FEATURE,
                user_id=user_id,
                calls=1,
                ref_id=look_id,
                provider="fashn",
                model="image-to-video",
                credits=FASHN_VIDEO_CREDITS,
                part="video",
                funding="budget" if funding else "free",
                plan=funding[0] if funding else None,
                period_key=funding[1] if funding else None,
                cost_usd_micro=fashn_credits.cost_usd_micro(FASHN_VIDEO_CREDITS, settings),
            )
        )
