"""CRM «Мудборд» → вкладка «Анкеты» (D-182, спека docs/research/mood-2026-10-10 §6, контракт).

Только чтение. Читают модераторы (`ModeratorUser`); ник, почта, имя и фото — только супер-админу.
Каждая выдача карточки с фото супер-админу пишется в журнал CRM (`MOODBOARD_PHOTO_VIEW`) —
условие юр-гейта 10.10. Ручки работают всегда, независимо от `MOODBOARD_ENABLED` (Дополнение
10.10): выключенный набор не прячет уже собранные анкеты.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

from app.api.deps import ModeratorUser, SessionDep, StorageDep, SuperAdminUser
from app.core.config import get_settings
from app.core.ratelimit import client_ip
from app.schemas.moodboard import AdminMoodboardCard, AdminMoodboardExport, AdminMoodboardList
from app.services import moodboard_package
from app.services import moodboard_service as svc
from app.services.admin_account_service import is_superadmin

router = APIRouter(prefix="/admin/moodboard", tags=["admin"])


@router.get("/applications", response_model=AdminMoodboardList)
async def list_applications(
    mod: ModeratorUser,
    session: SessionDep,
    status: Literal["DRAFT", "SUBMITTED"] | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> AdminMoodboardList:
    return await svc.list_applications(
        session,
        status=status,
        page=page,
        limit=limit,
        full=is_superadmin(mod, get_settings()),
    )


@router.get("/applications/{app_id}", response_model=AdminMoodboardCard)
async def get_application(
    app_id: int, mod: ModeratorUser, session: SessionDep, storage: StorageDep, request: Request
) -> AdminMoodboardCard:
    settings = get_settings()
    card = await svc.get_card(
        session,
        storage,
        app_id,
        full=is_superadmin(mod, settings),
        moderator_id=mod.id,
        moderator_ip=client_ip(request, settings)[:45],
    )
    await session.commit()  # запись журнала просмотров фото, если она была
    return card


@router.get("/applications/{app_id}/export", response_model=AdminMoodboardExport)
async def export_application(app_id: int, _: ModeratorUser, session: SessionDep) -> JSONResponse:
    """«Скачать JSON» для `bridge.py`: ответы, порядок метафор, русские имена, минуты."""
    data = await svc.export(session, app_id)
    return JSONResponse(
        content=data.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="moodboard-{app_id}.json"'},
    )


@router.get("/applications/{app_id}/package")
async def package_application(
    app_id: int, mod: SuperAdminUser, session: SessionDep, storage: StorageDep, request: Request
) -> Response:
    """«Скачать для генерации»: zip для ChatGPT (спека §10). Внутри анфас — только супер-админу,
    выдача пишется в журнал просмотров фото."""
    data = await moodboard_package.build(
        session,
        storage,
        app_id,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, get_settings())[:45],
    )
    await session.commit()  # запись журнала просмотров фото
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="mood-{app_id}.zip"'},
    )
