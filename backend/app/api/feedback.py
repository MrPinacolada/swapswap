"""Feedback endpoints (D-72 + ответы D-128): «Написать нам» — the alpha bug/wish channel, и
обратная сторона — ответ команды, который автор обращения читает в приложении. Thin router;
logic in feedback_service. Auth-required.

⚠️ Дневная квота (`enforce_feedback_quota`) висит ТОЛЬКО на POST /feedback. Ни чтение списка, ни
отметка прочтения ею не гейтятся: упершийся в лимит человек обязан дочитать ответ (приёмочный
критерий гейта, покрыт тестом).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import CurrentUser, RedisDep, SessionDep
from app.core.config import get_settings
from app.core.ratelimit import enforce_feedback_quota
from app.schemas.feedback import (
    FeedbackCreatedOut,
    FeedbackCreateIn,
    FeedbackItemOut,
    FeedbackReplyOut,
)
from app.services import feedback_service

router = APIRouter(prefix="/feedback", tags=["feedback"])
_settings = get_settings()

# Потолок страницы: 20 000 x limit(50) = миллион строк вглубь — заведомо дальше любой реальной
# истории обращений и заведомо ближе, чем переполнение bigint в OFFSET.
_MAX_PAGE = 20_000


@router.post("", status_code=201, response_model=FeedbackCreatedOut)
async def create_feedback(
    body: FeedbackCreateIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> FeedbackCreatedOut:
    """Submit one bug/wish/other (auth required). Body validation (trimmed non-empty, ≤2000) runs
    before this handler, so a bad body 422s without consuming quota. The per-day quota is checked
    (and counted only when admitted) before the insert."""
    await enforce_feedback_quota(redis, _settings, user_id=user.id)
    fb_id = await feedback_service.create_feedback(
        session,
        user_id=user.id,
        kind=body.kind,
        text=body.text,
        app_version=body.app_version,
        platform=body.platform,
    )
    await session.commit()
    return FeedbackCreatedOut(id=fb_id)


@router.get("", response_model=list[FeedbackItemOut])
async def list_my_feedback(
    user: CurrentUser,
    session: SessionDep,
    page: Annotated[int, Query(ge=1, le=_MAX_PAGE)] = 1,
    limit: int = 20,
) -> list[FeedbackItemOut]:
    """Мои обращения с ветками ответов, новые сверху. Offset-пагинация (история, не лента —
    Notes §13); тот же clamp page/limit, что у /points/transactions и /admin/feedback.

    У `page` — ВЕРХНЯЯ граница, а не только clamp снизу (гейт-прогон 2026-08-30). `?page=1e18`
    давал OFFSET за пределами bigint, asyncpg падал, и человек получал 500 вместо 422: ошибка
    ввода, отрендеренная как поломка сервера, плюс бесплатный шум в алертах.
    """
    limit = min(max(limit, 1), 50)  # clamp: отрицательный LIMIT в Postgres = LIMIT ALL
    offset = (max(page, 1) - 1) * limit
    rows = await feedback_service.list_user_feedback(
        session, user_id=user.id, limit=limit, offset=offset
    )
    return [
        FeedbackItemOut(
            id=r.id,
            kind=r.kind,
            text=r.text,
            status=r.status,
            created_at=r.created_at,
            resolved_at=r.resolved_at,
            # Автор реплики наружу не уходит: команда отвечает от лица сервиса (D-128).
            replies=[
                FeedbackReplyOut(id=x.id, text=x.text, created_at=x.created_at) for x in r.replies
            ],
            has_unread_reply=r.has_unread_reply,
        )
        for r in rows
    ]


@router.post("/{feedback_id}/read", status_code=204, response_class=Response)
async def mark_feedback_read(feedback_id: int, user: CurrentUser, session: SessionDep) -> Response:
    """Отметить ветку прочитанной. Идемпотентно (курсор двигается только вперёд, GREATEST).
    Чужое или несуществующее обращение → 404, не 403: анти-энумерация."""
    await feedback_service.mark_read(session, user_id=user.id, feedback_id=feedback_id)
    await session.commit()
    return Response(status_code=204)
