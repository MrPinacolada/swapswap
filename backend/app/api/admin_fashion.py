"""CRM «Мода» (спека tg-autopost §17.6, D-181).

Чтение — модераторы (`ModeratorUser`); правка гайда, выключатели, словарь и пересборка —
супер-админ (`SuperAdminUser`). Роутер тонкий: логика в `services/fashion/service.py`. Пересборка
внешних вызовов не делает: тренды собираются из уже собранных точек и наших сигналов.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import ModeratorUser, SessionDep, SuperAdminUser
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.schemas.fashion import (
    AxisLit,
    FashionPageOut,
    GuideIn,
    GuideOut,
    OkOut,
    OverrideIn,
    PhraseIn,
    PhraseListOut,
    PhraseOut,
    PhrasePatchIn,
    WeekOut,
)
from app.services.fashion import service as svc

router = APIRouter(prefix="/admin/fashion", tags=["admin"])


def _ip(request: Request) -> str | None:
    return client_ip(request, get_settings())


@router.get("", response_model=FashionPageOut)
async def fashion_page(_: ModeratorUser, session: SessionDep) -> FashionPageOut:
    return await svc.page(session, get_settings())


@router.put("/guide", response_model=GuideOut)
async def put_guide(
    body: GuideIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> GuideOut:
    return await svc.save_guide(session, body.text, actor_id=mod.id, actor_ip=_ip(request))


@router.put("/overrides", response_model=OkOut)
async def put_override(
    body: OverrideIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> OkOut:
    await svc.set_override(
        session, body.axis, body.value, body.mode, actor_id=mod.id, actor_ip=_ip(request)
    )
    return OkOut()


@router.get("/phrases", response_model=PhraseListOut)
async def list_phrases(
    _: ModeratorUser,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    axis: AxisLit | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PhraseListOut:
    return await svc.list_phrases(session, q=q, axis=axis, page=page, limit=limit)


@router.post("/phrases", response_model=PhraseOut, status_code=201)
async def create_phrase(
    body: PhraseIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> PhraseOut:
    return await svc.create_phrase(session, body, actor_id=mod.id, actor_ip=_ip(request))


@router.patch("/phrases/{phrase_id}", response_model=PhraseOut)
async def patch_phrase(
    phrase_id: int, body: PhrasePatchIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> PhraseOut:
    return await svc.patch_phrase(session, phrase_id, body, actor_id=mod.id, actor_ip=_ip(request))


@router.post("/rebuild", response_model=WeekOut)
async def rebuild(mod: SuperAdminUser, session: SessionDep, request: Request) -> WeekOut:
    week = await svc.rebuild(session, get_settings(), actor_id=mod.id, actor_ip=_ip(request))
    if week is None:  # pragma: no cover — сборка всегда пишет строку недели
        raise AppError("fashion_no_week", "Тренды не собрались.", 409)
    return week
