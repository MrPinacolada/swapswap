"""Примерка входа SWAP 2.0 (волна 1, `08-wave1-spec.md` §2.4).

Образ входа — обычный `Look(kind="onboarding")`: вещи магазина переносятся в Шкаф как
`WardrobeItem(SHOP_PRODUCT)` (`wardrobe_service.add_shop_product`), и рендер идёт нынешней цепочкой.
Перенос — здесь, в воркере: `add_shop_product` синхронно качает картинку с CDN магазина, и ручке
входа ждать этого незачем (architect 4).

Правила (security H-1, BA, architect 19.10):
- задача идёт под тем же локом `_SLATE_LOCK`, что образ дня: иначе вход и образ дня одного
  человека ушли бы в fashn параллельно (инцидент 25.08);
- режим — `tryon_generation_mode_onboarding` (quality), на ней не больше
  `onboarding_chain_max_garments` вещей (владелец 19.10: две), третья — пэкшотом в полосе;
- строки расхода — `feature="onboarding_look", part="onboarding", funding="free"`;
- до провайдера дело не дошло (нет фото, нет вещей, отозвали согласие) — грант входа возвращается:
  сбой нашей очереди не сжигает человеку бесплатный вход навсегда.
"""

from __future__ import annotations

import contextlib
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.errors import AppError
from app.models.enums import LookSlot
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopProduct
from app.models.user import User
from app.services import (
    free_grants,
    look_service,
    look_tryon,
    onboarding2_service,
    wardrobe_service,
)
from app.services.storage import StorageProvider
from app.workers import enqueue
from app.workers.look_tryon import (
    _SLATE_LOCK,
    _SLATE_LOCK_TTL,
    _SLATE_MAX_ATTEMPTS,
    _SLATE_RETRY_SEC,
    process_look_tryon,
)
from app.ws.manager import manager

_log = logging.getLogger("swap.onboarding_tryon")

FEATURE = "onboarding_look"
USAGE = {"part": "onboarding", "funding": "free"}


async def run_onboarding_tryon(
    ctx: dict[str, Any],
    user_id: int,
    look_id: int,
    members: list[list[Any]],
    attempt: int = 0,
) -> None:
    redis = ctx.get("redis")
    lock = _SLATE_LOCK.format(user_id=user_id)
    if redis is not None and not await redis.set(lock, str(look_id), nx=True, ex=_SLATE_LOCK_TTL):
        if attempt >= _SLATE_MAX_ATTEMPTS:
            _log.warning(
                "onboarding tryon user=%s look=%s: очередь занята, сдаюсь", user_id, look_id
            )
            await _give_up(user_id, look_id)
            return
        await redis.enqueue_job(
            "run_onboarding_tryon",
            user_id,
            look_id,
            members,
            attempt + 1,
            _defer_by=timedelta(seconds=_SLATE_RETRY_SEC),
        )
        return
    try:
        await process_onboarding_tryon(ctx["storage"], user_id, look_id, members)
    finally:
        if redis is not None:
            with contextlib.suppress(Exception):
                await redis.delete(lock)


async def process_onboarding_tryon(
    storage: StorageProvider, user_id: int, look_id: int, members: list[list[Any]]
) -> None:
    settings = get_settings()
    prepared = await _prepare(storage, user_id, look_id, members)
    if prepared is None:
        await _give_up(user_id, look_id)
        return
    plan, body_key = prepared
    if settings.onboarding_video_enabled:
        # Видео — эффект входа: приложение ждёт его на экране ожидания (владелец 26.10). Помечаем
        # до кадра, иначе между «кадр готов» и постановкой видео был миг, когда сервер про видео
        # ещё не знал, и приложение уходило на раскрытие без него.
        await _set_video(look_id, "queued")
    await process_look_tryon(
        SessionFactory,
        storage,
        user_id=user_id,
        look_id=look_id,
        body_key=body_key,
        plan=plan,
        charge="",
        persist_model=True,
        generation_mode=settings.tryon_generation_mode_onboarding,
        kind=FEATURE,
        usage=USAGE,
        # Пока она в приложении, раскрытие и есть ответ — пуш не нужен (сверка 25.10).
        quiet_if_active=True,
        partial_push="look:tryon_failed",
        defer_quiet=True,
    )
    if await _provider_calls(look_id) == 0:
        # Цепочка встала до первого вызова (согласие отозвали между шагами, вещь пропала) —
        # грант не потрачен, возвращаем.
        await _release(user_id)
        await _set_video(look_id, None)
        return
    # §2.4 п. 6: частичный кадр на входе — сбой и повтор (начало цепочки уже в кэше кадров), а не
    # раскрытие «наполовину одетой» (tester 19.10 M-3). Грант при этом уже потрачен.
    half: str | None = None
    async with SessionFactory() as session, session.begin():
        row = await session.scalar(
            select(Look).where(Look.id == look_id, Look.render_state == "partial")
        )
        if row is not None:
            half = row.tryon_result_key
            row.render_state = "failed"
            row.tryon_result_key = None
    # Полукадр не показываем ни на «Сегодня», ни героиней стены: ключ снят, файл — следом
    # (не удалится — подберёт свип сирот `tryon/`).
    if half:
        with contextlib.suppress(Exception):
            await storage.delete(half)
    await _maybe_video(user_id, look_id)


async def _set_video(look_id: int, state: str | None) -> None:
    async with SessionFactory() as session, session.begin():
        await session.execute(update(Look).where(Look.id == look_id).values(video_state=state))


async def _maybe_video(user_id: int, look_id: int) -> None:
    """Видео первого образа (§2.5): только на полном кадре и при включённой настройке. Кадра нет —
    отметка «видео будет» снимается; постановка не удалась — `failed`: приложение не ждёт видео,
    раскрытие на фото."""
    if not get_settings().onboarding_video_enabled:
        return
    async with SessionFactory() as session:
        look = await session.get(Look, look_id)
        if look is None or look.video_state not in (None, "queued"):
            return
        if look.render_state != "ready":
            # Сбой или полукадр: видео не будет, пока повтор не даст полный кадр (он пометит снова).
            await _set_video(look_id, None)
            return
    try:
        await enqueue.enqueue_look_video(user_id, look_id)
    except Exception:  # noqa: BLE001
        _log.warning("look video enqueue failed look=%s", look_id)
        await _set_video(look_id, "failed")
        return
    await _set_video(look_id, "queued")


async def _prepare(
    storage: StorageProvider, user_id: int, look_id: int, members: list[list[Any]]
) -> tuple[list[dict[str, Any]], str] | None:
    """Перенести вещи образа в Шкаф (один раз: повтор переиспользует `LookItem`) и собрать план.
    `None` — рендерить нечего или не на ком."""
    created: list[int] = []
    prepared = await _prepare_rows(storage, user_id, look_id, members, created)
    # Вырезка фона — после commit, как у «В шкаф» из ленты: иначе вещи входа навсегда висели бы
    # скелетоном в Шкафу (tester 19.10 N-1). Пэкшот — наш кадр, вырезка бесплатна, без задержки.
    for wid in created:
        try:
            await enqueue.enqueue_bg_removal(wid)
        except Exception:  # noqa: BLE001 — свип зависших вырезок переведёт её в «Повторить»
            _log.warning("onboarding: bg removal enqueue failed item=%s", wid)
    return prepared


async def _prepare_rows(
    storage: StorageProvider,
    user_id: int,
    look_id: int,
    members: list[list[Any]],
    created: list[int],
) -> tuple[list[dict[str, Any]], str] | None:
    settings = get_settings()
    async with SessionFactory() as session, session.begin():
        user = await session.get(User, user_id)
        look = await session.get(Look, look_id)
        if user is None or look is None or look.user_id != user_id or look.kind != "onboarding":
            return None
        if not onboarding2_service.has_body_photo(user):
            return None
        have = await look_service.members_for(session, [look_id])
        if not have.get(look_id):
            for slot, product_id in members:
                product = await session.get(ShopProduct, int(product_id))
                if product is None:
                    continue
                try:
                    wi, was_created = await wardrobe_service.add_shop_product(
                        session,
                        storage,
                        user_id=user_id,
                        product=product,
                        max_dim=settings.image_max_dimension,
                        max_photo_bytes=settings.max_photo_bytes,
                    )
                except AppError:
                    continue  # CDN магазина не отдал картинку — образ без этой вещи
                if was_created:
                    created.append(wi.id)
                session.add(LookItem(look_id=look_id, wardrobe_item_id=wi.id, slot=LookSlot(slot)))
            await session.flush()
            have = await look_service.members_for(session, [look_id])
        rows = have.get(look_id, [])
        plan = look_tryon.build_plan([(li.slot, wi) for li, wi in rows])
        plan = plan[: settings.onboarding_chain_max_garments]
        if not plan:
            return None
        return [dict(step.__dict__) for step in plan], str(user.tryon_model_key)


async def _provider_calls(look_id: int) -> int:
    async with SessionFactory() as session:
        return int(
            await session.scalar(
                select(func.coalesce(func.sum(FeatureUsage.calls), 0)).where(
                    FeatureUsage.feature == FEATURE, FeatureUsage.ref_id == look_id
                )
            )
            or 0
        )


async def _give_up(user_id: int, look_id: int) -> None:
    """Рендера не будет: статус в базу (экран входа покажет раскладку) и грант назад, если
    прошлые попытки этого образа ни разу не дошли до провайдера."""
    async with SessionFactory() as session, session.begin():
        await session.execute(
            update(Look)
            .where(Look.id == look_id, Look.user_id == user_id)
            .values(render_state="failed")
        )
    if await _provider_calls(look_id) == 0:
        await _release(user_id)
    # Экран ожидания узнаёт о сдаче сразу, а не через опрос (tester 19.10 M-4).
    with contextlib.suppress(Exception):
        await manager.send_to_user(
            user_id, {"type": "look:tryon_failed", "look_id": look_id, "slot": None}
        )


async def _release(user_id: int) -> None:
    settings = get_settings()
    async with SessionFactory() as session, session.begin():
        phone = await session.scalar(select(User.phone).where(User.id == user_id))
        if phone:
            await free_grants.release(session, settings, phone=str(phone), kind="onboarding")
