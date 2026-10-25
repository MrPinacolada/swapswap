"""D-166: промокоды для листовок в CRM — выпуск, список, показ кода, отзыв, погасившие.

Всё только `SuperAdminUser` (второй фактор D-87, как у D-151). Полный код отдают две ручки —
создание и показ; обе с `no-store`, показ пишется в аудит. Список несёт только `last4`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import SessionDep, SessionmakerDep, SuperAdminUser, require_darom_enabled
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.schemas.promo import (
    PromoCampaignCodeOut,
    PromoCampaignCreatedOut,
    PromoCampaignCreateIn,
    PromoCampaignListOut,
    PromoCampaignRedemptionListOut,
    PromoCampaignRedemptionRow,
    PromoCampaignRow,
)
from app.services import promo_campaign_service as svc
from app.services.promo_campaign_service import StatusFilter

router = APIRouter(prefix="/admin/promo-campaigns", tags=["admin"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _row(r: svc.Row, now: datetime) -> PromoCampaignRow:
    c = r.campaign
    return PromoCampaignRow(
        id=c.id,
        label=c.label,
        last4=c.code_last4,
        points=c.points,
        status=svc.status_of(c, now),
        created_at=c.created_at,
        created_by_name=r.created_by_name,
        expires_at=c.expires_at,
        max_redemptions=c.max_redemptions,
        daily_max_redemptions=c.daily_max_redemptions,
        redemptions_count=c.redemptions_count,
        today_redemptions=r.today_redemptions,
        emitted_points=c.points * c.redemptions_count,
        revoked_at=c.revoked_at,
    )


# Волна 7 (security L5): выпуск кодов на баллы — только при живом Даром; отзыв доступен всегда.
@router.post(
    "",
    response_model=PromoCampaignCreatedOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_darom_enabled)],
)
async def create_campaign(
    body: PromoCampaignCreateIn,
    mod: SuperAdminUser,
    sm: SessionmakerDep,
    request: Request,
    response: Response,
) -> PromoCampaignCreatedOut:
    _no_store(response)
    settings = get_settings()
    if body.points > settings.promo_code_max_points:
        raise AppError(
            "validation_error",
            f"points: номинал не больше {settings.promo_code_max_points}.",
            422,
        )
    daily = body.daily_max_redemptions or min(
        svc.DEFAULT_DAILY_MAX_REDEMPTIONS, body.max_redemptions
    )
    if daily > body.max_redemptions:
        raise AppError(
            "validation_error",
            "daily_max_redemptions: в сутки не больше, чем всего.",
            422,
        )
    created = await svc.create(
        sm,
        settings,
        label=body.label,
        points=body.points,
        expires_in_days=body.expires_in_days,
        max_redemptions=body.max_redemptions,
        daily_max_redemptions=daily,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, settings),
    )
    c = created.campaign
    return PromoCampaignCreatedOut(
        id=c.id,
        code=created.display,
        last4=c.code_last4,
        label=c.label,
        points=c.points,
        expires_at=c.expires_at,
        max_redemptions=c.max_redemptions,
        daily_max_redemptions=c.daily_max_redemptions,
        created_at=c.created_at,
    )


@router.get("", response_model=PromoCampaignListOut)
async def list_campaigns(
    _: SuperAdminUser,
    session: SessionDep,
    status_: Annotated[StatusFilter, Query(alias="status")] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PromoCampaignListOut:
    settings = get_settings()
    now = datetime.now(UTC)
    rows, total = await svc.list_campaigns(session, status=status_, page=page, limit=limit)
    return PromoCampaignListOut(
        items=[_row(r, now) for r in rows],
        total=total,
        today_emitted=await svc.today_emitted(session, now),
        daily_cap=settings.promo_campaign_daily_emission_max_points,
        enabled=settings.promo_enabled,
    )


@router.post("/{campaign_id}/reveal-code", response_model=PromoCampaignCodeOut)
async def reveal_code(
    campaign_id: int,
    mod: SuperAdminUser,
    sm: SessionmakerDep,
    request: Request,
    response: Response,
) -> PromoCampaignCodeOut:
    """POST, а не GET: у показа есть след — строка аудита."""
    _no_store(response)
    settings = get_settings()
    code = await svc.reveal_code(
        sm,
        settings,
        campaign_id=campaign_id,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, settings),
    )
    return PromoCampaignCodeOut(code=code)


@router.post("/{campaign_id}/revoke", response_model=PromoCampaignRow)
async def revoke_campaign(
    campaign_id: int, mod: SuperAdminUser, sm: SessionmakerDep, request: Request
) -> PromoCampaignRow:
    settings = get_settings()
    row = await svc.revoke(
        sm,
        campaign_id=campaign_id,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, settings),
    )
    return _row(row, datetime.now(UTC))


@router.get("/{campaign_id}/redemptions", response_model=PromoCampaignRedemptionListOut)
async def list_redemptions(
    campaign_id: int,
    _: SuperAdminUser,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PromoCampaignRedemptionListOut:
    rows, total = await svc.list_redemptions(
        session, campaign_id=campaign_id, page=page, limit=limit
    )
    return PromoCampaignRedemptionListOut(
        items=[
            PromoCampaignRedemptionRow(
                user_id=r.user_id, user_name=r.user_name, points=r.points, created_at=r.created_at
            )
            for r in rows
        ],
        total=total,
    )
