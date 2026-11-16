"""Нить — переписка с ИИ-стилистом (SWAP 2.0, волна 4, `18-wave4-spec.md` шаг 1). Тексты
переписки — ПД: в аналитику и логи не уходят (только id, длины и коды причин).
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, Response, UploadFile, status

from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    StylistAnswerEnqueueDep,
    TryonSavedEnqueueDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, enforce
from app.models.new_accent import StylistMessage
from app.schemas.stylist import (
    StylistLookRead,
    StylistMehIn,
    StylistMessageRead,
    StylistPhotoRead,
    StylistReactionRead,
    StylistReportIn,
    StylistSendIn,
    StylistSendRead,
    StylistThreadRead,
)
from app.services import consent_gate, ops_notify, style_service
from app.services.images import process_image_full_async, read_upload_capped
from app.services.stylist import on_me, reactions, reports, thread

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/stylist", tags=["stylist"])


async def _enqueue_or_fail(
    sm: SessionmakerDep, enqueue: StylistAnswerEnqueueDep, answer_id: int
) -> bool:
    """После коммита — в очередь. Очередь не приняла — ответ сразу `failed(provider)`: иначе пузырь
    «думает» висел бы до свипа (как у фоновой примерки, волна 3)."""
    try:
        await enqueue(answer_id)
        return True
    except Exception:  # noqa: BLE001 — Valkey/arq лёг; ответ не должен висеть
        _log.warning("stylist enqueue failed answer=%s", answer_id, exc_info=True)
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id, with_for_update=True)
        if row is not None and row.status == "queued":
            row.status = "failed"
            row.payload = {**(row.payload or {}), "failure": "provider"}
    return False


@router.get("/thread", response_model=StylistThreadRead)
async def get_thread(
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    before_id: Annotated[int | None, Query(gt=0)] = None,
    after_id: Annotated[int | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=thread.PAGE_MAX)] = thread.PAGE_DEFAULT,
) -> StylistThreadRead:
    return await thread.thread(
        session, storage, get_settings(), user, before_id=before_id, after_id=after_id, limit=limit
    )


@router.post("/messages", response_model=StylistSendRead, status_code=status.HTTP_202_ACCEPTED)
async def send_message(
    body: StylistSendIn,
    response: Response,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
    sm: SessionmakerDep,
    enqueue: StylistAnswerEnqueueDep,
) -> StylistSendRead:
    sent = await thread.send(session, redis, get_settings(), user, body)
    reads = await thread.read_messages(session, storage, user.id, [sent.question, sent.answer])
    await session.commit()
    if not sent.created:
        response.status_code = status.HTTP_200_OK  # повтор того же `client_msg_id`
        return StylistSendRead(question=reads[0], answer=reads[1])
    if body.photo_id:
        # Слот фото одноразовый: второе сообщение с тем же `photo_id` не пройдёт.
        with contextlib.suppress(Exception):
            await redis.delete(thread.photo_slot_key(user.id, body.photo_id))
    if not sent.enqueue:
        return StylistSendRead(question=reads[0], answer=reads[1])
    if not await _enqueue_or_fail(sm, enqueue, sent.answer.id):
        reads[1] = reads[1].model_copy(update={"status": "failed", "failure": "provider"})
    return StylistSendRead(question=reads[0], answer=reads[1])


@router.post("/messages/{answer_id}/retry", response_model=StylistMessageRead)
async def retry_answer(
    answer_id: int,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
    sm: SessionmakerDep,
    enqueue: StylistAnswerEnqueueDep,
) -> StylistMessageRead:
    answer = await thread.retry(session, redis, get_settings(), user, answer_id)
    read = (await thread.read_messages(session, storage, user.id, [answer]))[0]
    await session.commit()
    if not await _enqueue_or_fail(sm, enqueue, answer.id):
        read = read.model_copy(update={"status": "failed", "failure": "provider"})
    return read


@router.post("/photo", response_model=StylistPhotoRead, status_code=status.HTTP_201_CREATED)
async def upload_photo(
    user: ActiveUser,
    redis: RedisDep,
    storage: StorageDep,
    photo: Annotated[UploadFile, File()],
) -> StylistPhotoRead:
    """Фото к вопросу (шаг 4): EXIF и GPS снимаются, ужатие до 1600, как в чате; объект в
    приватном `stylist/{uid}/…`. Отдаёт `photo_id` на 15 минут — вопрос ссылается на него. Свой
    потолок в сутки, не квота Шкафа. Разбор кадра — в ответе, после проверки согласия ещё раз."""
    settings = get_settings()
    if not thread.available(settings):
        raise AppError("stylist_unavailable", "Нить сейчас недоступна.", 503)
    if consent_gate.is_demo_2_0(user):
        # Демо-логин сторов — общий аккаунт: чужие фото в одном треде и платный разбор на всех
        # (security L-2, 22.10; то же условие, что у фото тела, L-7 от 19.10).
        raise AppError("stylist_photo_demo", "В демо-режиме фото не отправляются.", 403)
    if not consent_gate.foreign_allowed(user, "stylist"):
        raise thread.StylistConsent()
    await enforce(
        redis, [Window(f"rl:stylist:photo:{user.id}", settings.stylist_photo_per_day, 86_400)]
    )
    raw = await read_upload_capped(photo, settings.max_photo_bytes)
    if len(raw) > settings.max_photo_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Нужно до 8 МБ.", 422)
    img = await process_image_full_async(raw, settings.chat_photo_max_dimension)
    key = f"stylist/{user.id}/{uuid.uuid4().hex}.{img.ext}"
    await storage.put(key, img.data, img.content_type)
    try:
        photo_id, expires = await thread.hold_photo(redis, user.id, key)
    except Exception:
        with contextlib.suppress(Exception):
            await storage.delete(key)
        raise
    return StylistPhotoRead(photo_id=photo_id, expires_at=expires)


@router.delete("/thread", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def clear_thread(
    user: ActiveUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> Response:
    """Разговор, память и слой Нити в лупе (7.6 п. 1); ♥ на её образах остаются."""
    keys = await thread.clear(session, user.id)
    await session.commit()
    await style_service.forget(redis, user.id)
    for key in keys:
        with contextlib.suppress(Exception):
            await storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _look_read(
    session: SessionDep, storage: StorageDep, user_id: int, answer_id: int, n: int
) -> StylistLookRead:
    row = await session.get(StylistMessage, answer_id)
    if row is None:  # не бывает: ручки ниже уже нашли его под блокировкой
        raise AppError("not_found", "Ответ не найден.", 404)
    read = (await thread.read_messages(session, storage, user_id, [row]))[0]
    return read.looks[n]


@router.post("/messages/{answer_id}/looks/{n}/like", response_model=StylistReactionRead)
async def like_look(
    answer_id: int,
    n: int,
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> StylistReactionRead:
    """♥: образ на полку, вещи магазина — в Шкаф «Из магазинов» (решение владельца 21.10)."""
    got = await reactions.like(
        session, storage, get_settings(), user_id=user.id, answer_id=answer_id, n=n
    )
    look = await _look_read(session, storage, user.id, answer_id, n)
    await session.commit()
    for wid in got.added_wids:
        with contextlib.suppress(Exception):
            await enqueue_bg(wid)
    return StylistReactionRead(look=look, not_added=got.not_added)


@router.delete("/messages/{answer_id}/looks/{n}/like", response_model=StylistReactionRead)
async def unlike_look(
    answer_id: int, n: int, user: ActiveUser, session: SessionDep, storage: StorageDep
) -> StylistReactionRead:
    await reactions.unlike(session, user_id=user.id, answer_id=answer_id, n=n)
    look = await _look_read(session, storage, user.id, answer_id, n)
    await session.commit()
    return StylistReactionRead(look=look)


@router.post("/messages/{answer_id}/looks/{n}/meh", response_model=StylistReactionRead)
async def meh_look(
    answer_id: int,
    n: int,
    body: StylistMehIn,
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
) -> StylistReactionRead:
    await reactions.meh(
        session, user_id=user.id, answer_id=answer_id, n=n, reasons=list(body.reasons)
    )
    look = await _look_read(session, storage, user.id, answer_id, n)
    await session.commit()
    return StylistReactionRead(look=look)


@router.delete("/messages/{answer_id}/looks/{n}/meh", response_model=StylistReactionRead)
async def unmeh_look(
    answer_id: int, n: int, user: ActiveUser, session: SessionDep, storage: StorageDep
) -> StylistReactionRead:
    await reactions.unmeh(session, user_id=user.id, answer_id=answer_id, n=n)
    look = await _look_read(session, storage, user.id, answer_id, n)
    await session.commit()
    return StylistReactionRead(look=look)


#: Сколько запусков «На мне» в минуту: кнопок на экране несколько, а отрисовка одна за раз.
ON_ME_PER_MIN = 6


@router.post(
    "/messages/{answer_id}/looks/{n}/on-me",
    response_model=StylistReactionRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def look_on_me(
    answer_id: int,
    n: int,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    sm: SessionmakerDep,
    storage: StorageDep,
    enqueue: TryonSavedEnqueueDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> StylistReactionRead:
    """«На мне» (SPEC-2, шаг 12): образ из ответа рисуется на её фигуре; готовый кадр приходит
    тем же событием сокета, что ответ. 402 `stylist_on_me_limit` — образов на фото сейчас нет,
    409 `model_required` — нет ни фото, ни фигуры. Повтор по тому же образу ничего не ставит."""
    await enforce(redis, [Window(f"rl:stylist:on_me:{user.id}", ON_ME_PER_MIN, 60)])
    added = await on_me.start(
        session,
        redis,
        sm,
        storage,
        get_settings(),
        enqueue,
        user=user,
        answer_id=answer_id,
        n=n,
    )
    look = await _look_read(session, storage, user.id, answer_id, n)
    for wid in added:
        with contextlib.suppress(Exception):
            await enqueue_bg(wid)
    return StylistReactionRead(look=look, not_added=[])


@router.post(
    "/messages/{answer_id}/report", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
async def report_answer(
    answer_id: int,
    body: StylistReportIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    sm: SessionmakerDep,
) -> Response:
    """Жалоба на ответ (шаг 5). «Про фигуру, вес или здоровье» — сразу в служебный бот."""
    row, created = await reports.report(
        session,
        redis,
        user_id=user.id,
        answer_id=answer_id,
        reason=body.reason,
        comment=body.comment,
    )
    await session.commit()
    if created and row.reason == "body_health":
        await ops_notify.send(
            sm,
            redis,
            get_settings(),
            event=ops_notify.OpsEvent.STYLIST_REPORT,
            entity_id=row.id,
            payload={"report_id": row.id},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
