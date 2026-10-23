"""CRM «Жалобы» → вкладка «Мудборд» (волна 5, `21-wave5-spec.md` 9.4).

Очередь жалоб на коллаж: превью подписанной ссылкой, причина, комментарий, «Разобрано» и
«Исправлено», заметка. Только модератор и выше; просмотр очереди (с id снимков — там бывает её
лицо) и каждый разбор пишутся в журнал CRM. Ручки работают при любом `MOOD_COLLAGE_ENABLED`.

Коллаж с её лицом видит только супер-админ (владелец 23.10, как фото анкеты D-182): модератору
приходит жалоба без ссылки и с `image_hidden`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from app.api.deps import ModeratorUser, SessionDep, StorageDep
from app.core.config import get_settings
from app.core.ratelimit import client_ip
from app.models.new_accent import MoodReport
from app.schemas.style import (
    AdminMoodReportItem,
    AdminMoodReportList,
    AdminMoodReportResolveIn,
)
from app.services import admin_account_service
from app.services.mood import builds as mood_builds
from app.services.storage import StorageProvider

router = APIRouter(prefix="/admin/mood-reports", tags=["admin"])

#: Превью в очереди живёт коротко: модератор смотрит сейчас, ссылка не должна гулять.
PREVIEW_TTL_SEC = 600


def _item(row: MoodReport, storage: StorageProvider, sees_face: bool) -> AdminMoodReportItem:
    url = None
    hidden = row.face_used and not sees_face
    if row.collage_key and not hidden:
        try:
            url = storage.url(row.collage_key, ttl_sec=PREVIEW_TTL_SEC)
        except Exception:  # noqa: BLE001 — объект мог уйти со сборкой; жалоба остаётся
            url = None
    return AdminMoodReportItem(
        id=row.id,
        created_at=row.created_at,
        build_id=row.build_id,
        reason=row.reason,
        comment=row.comment,
        image_url=url,
        image_hidden=hidden,
        face_used=row.face_used,
        model=row.model,
        status=row.status,
        reviewed_at=row.reviewed_at,
        note=row.note,
    )


@router.get("", response_model=AdminMoodReportList)
async def list_reports(
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
    status: Literal["new", "reviewed", "actioned"] | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> AdminMoodReportList:
    rows, total = await mood_builds.list_for_crm(
        session,
        status=status,
        page=page,
        limit=limit,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, get_settings())[:45],
    )
    await session.commit()  # запись журнала просмотров
    sees_face = admin_account_service.is_superadmin(mod, get_settings())
    return AdminMoodReportList(
        items=[_item(r, storage, sees_face) for r in rows], total=total, page=page, limit=limit
    )


@router.post("/{report_id}/resolve", response_model=AdminMoodReportItem)
async def resolve_report(
    report_id: int,
    body: AdminMoodReportResolveIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> AdminMoodReportItem:
    row = await mood_builds.resolve(
        session,
        report_id=report_id,
        status=body.status,
        note=body.note,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, get_settings())[:45],
    )
    await session.commit()
    await session.refresh(row)
    return _item(row, storage, admin_account_service.is_superadmin(mod, get_settings()))
