"""CRM «Жалобы» → вкладка «Нить» (волна 4, `18-wave4-spec.md` 5.3).

Очередь жалоб на ответы Нити: снимок вопроса и ответа, «Разобрано» и «Исправлено», заметка. Только
модератор и выше; просмотр очереди и каждый разбор пишутся в журнал CRM. Ручки работают при любом
`STYLIST_ENABLED`: выключенная Нить не прячет уже собранные жалобы.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import ModeratorUser, SessionDep
from app.core.config import get_settings
from app.core.ratelimit import client_ip
from app.models.new_accent import StylistReport
from app.schemas.stylist import (
    AdminStylistReportItem,
    AdminStylistReportList,
    AdminStylistReportResolveIn,
    StylistReportStatus,
)
from app.services.stylist import reports

router = APIRouter(prefix="/admin/stylist-reports", tags=["admin"])


def _item(row: StylistReport) -> AdminStylistReportItem:
    return AdminStylistReportItem.model_validate(
        {
            "id": row.id,
            "created_at": row.created_at,
            "user_id": row.user_id,
            "reason": row.reason,
            "comment": row.comment,
            "question_text": row.question_text,
            "answer_text": row.answer_text,
            "answer_looks": list(row.answer_looks or ()),
            "model": row.model,
            "prompt_v": row.prompt_v,
            "status": row.status,
            "reviewed_by": row.reviewed_by,
            "reviewed_at": row.reviewed_at,
            "note": row.note,
        }
    )


@router.get("", response_model=AdminStylistReportList)
async def list_reports(
    mod: ModeratorUser,
    session: SessionDep,
    request: Request,
    status: StylistReportStatus | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> AdminStylistReportList:
    rows, total = await reports.list_for_crm(
        session,
        status=status,
        page=page,
        limit=limit,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, get_settings())[:45],
    )
    await session.commit()  # запись журнала просмотров
    return AdminStylistReportList(items=[_item(r) for r in rows], total=total)


@router.post("/{report_id}/resolve", response_model=AdminStylistReportItem)
async def resolve_report(
    report_id: int,
    body: AdminStylistReportResolveIn,
    mod: ModeratorUser,
    session: SessionDep,
    request: Request,
) -> AdminStylistReportItem:
    row = await reports.resolve(
        session,
        report_id=report_id,
        status=body.status,
        note=body.note,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, get_settings())[:45],
    )
    await session.commit()
    await session.refresh(row)
    return _item(row)
