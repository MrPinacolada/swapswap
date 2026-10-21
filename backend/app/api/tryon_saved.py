"""Примерка одной вещи фоном (SWAP 2.0, волна 3, `14-wave3-spec.md` 5.2): 13е / 13е′ в ленте,
экран товара, карточка образа, «Примерить на себе» в карте знака. За флагом 2.0; посеву закрыто.

Логику держит `services/tryon_saved`; здесь — лимит, коды ответа и зависимости очереди."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.api.deps import (
    ActiveUser,
    BgRemovalEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    TryonSavedEnqueueDep,
    require_new_accent_enabled,
)
from app.core.config import get_settings
from app.core.ratelimit import Window, enforce
from app.schemas.tryon_saved import TryonSavedIn, TryonSavedRead
from app.services import tryon_saved

router = APIRouter(
    prefix="/tryon/saved", tags=["tryon"], dependencies=[Depends(require_new_accent_enabled)]
)


@router.post("", response_model=TryonSavedRead, status_code=202)
async def start(
    body: TryonSavedIn,
    response: Response,
    user: ActiveUser,
    session: SessionDep,
    sm: SessionmakerDep,
    redis: RedisDep,
    storage: StorageDep,
    enqueue: TryonSavedEnqueueDep,
    enqueue_bg: BgRemovalEnqueueDep,
) -> TryonSavedRead:
    """202 — запущено; 200 — повтор того же `req_id`, ничего не списано. 403 согласие, 409
    фигура, 422 не примеряется, 429 идёт другая (`details.look_id`), 402 `no_credits`, 503
    провайдер лежит или очередь не приняла (списанное возвращено)."""
    await enforce(redis, [Window(f"rl:tryon-saved:{user.id}", 20, 60)])
    out, created = await tryon_saved.start(
        session,
        sm,
        redis,
        storage,
        get_settings(),
        user,
        body,
        enqueue=enqueue,
        enqueue_bg=enqueue_bg,
    )
    if not created:
        response.status_code = 200
    return out


@router.get("/pending", response_model=list[TryonSavedRead])
async def pending(
    user: ActiveUser, session: SessionDep, storage: StorageDep
) -> list[TryonSavedRead]:
    """Восстановление после выгрузки: идущие и готовые, ещё не показанные в ленте."""
    return await tryon_saved.pending(session, storage, user_id=user.id)


@router.get("/{look_id}", response_model=TryonSavedRead)
async def get_one(
    look_id: int, user: ActiveUser, session: SessionDep, storage: StorageDep
) -> TryonSavedRead:
    return await tryon_saved.get(session, storage, user_id=user.id, look_id=look_id)


@router.post("/{look_id}/seen", status_code=204, response_class=Response)
async def seen(look_id: int, user: ActiveUser, session: SessionDep) -> Response:
    """Готовую показали в ленте (`looks.surfaced_at`): вставка больше не повторяется."""
    await tryon_saved.mark_seen(session, user_id=user.id, look_id=look_id)
    await session.commit()
    return Response(status_code=204)
