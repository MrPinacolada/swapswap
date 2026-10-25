"""D-151: промокоды в CRM — выпуск, список, отзыв. Всё только `SuperAdminUser`.

Второй фактор: `SuperAdminUser` поверх `get_moderator` → `_require_passkey_factor` (D-87) — тот
же гейт, что у ручной коррекции баланса (`POST /admin/billing/adjust`); отдельной проверки `amr`
на отдельных ручках в проекте нет, и заводить её точечно здесь значило бы разъехаться с ним.

Полный код отдаётся ОДИН раз — в ответе на создание; список несёт только `last4`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import SessionDep, SessionmakerDep, SuperAdminUser, require_darom_enabled
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.schemas.promo import PromoCodeListOut, PromoCodeRow, PromoCreatedOut, PromoCreateIn
from app.services import promo_service
from app.services.promo_service import StatusFilter

router = APIRouter(prefix="/admin/promo-codes", tags=["admin"])


def _row(r: promo_service.Row, now: datetime) -> PromoCodeRow:
    c = r.code
    return PromoCodeRow(
        id=c.id,
        last4=c.code_last4,
        points=c.points,
        status=promo_service.status_of(c, now),
        created_at=c.created_at,
        created_by_name=r.created_by_name,
        expires_at=c.expires_at,
        redeemed_at=c.redeemed_at,
        redeemed_by_id=c.redeemed_by_id,
        redeemed_by_name=r.redeemed_by_name,
        revoked_at=c.revoked_at,
    )


# Волна 7 (security L5): выпуск кодов на баллы — только при живом Даром; отзыв доступен всегда.
@router.post(
    "",
    response_model=PromoCreatedOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_darom_enabled)],
)
async def create_code(
    body: PromoCreateIn,
    mod: SuperAdminUser,
    sm: SessionmakerDep,
    request: Request,
    response: Response,
) -> PromoCreatedOut:
    # Security 24.09 (M-2): в ответе ПОЛНЫЙ код — ни браузер, ни прокси его не кэшируют.
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    settings = get_settings()
    if body.points > settings.promo_code_max_points:
        raise AppError(
            "validation_error",
            f"points: номинал не больше {settings.promo_code_max_points}.",
            422,
        )
    created = await promo_service.create(
        sm,
        settings,
        points=body.points,
        moderator_id=mod.id,
        moderator_ip=client_ip(request, settings),
    )
    c = created.code
    return PromoCreatedOut(
        id=c.id,
        code=created.display,
        last4=c.code_last4,
        points=c.points,
        expires_at=c.expires_at,
        created_at=c.created_at,
    )


@router.get("", response_model=PromoCodeListOut)
async def list_codes(
    _: SuperAdminUser,
    session: SessionDep,
    status_: Annotated[StatusFilter, Query(alias="status")] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PromoCodeListOut:
    settings = get_settings()
    now = datetime.now(UTC)
    rows, total = await promo_service.list_codes(session, status=status_, page=page, limit=limit)
    return PromoCodeListOut(
        items=[_row(r, now) for r in rows],
        total=total,
        today_emitted=await promo_service.today_emitted(session, now),
        daily_cap=settings.promo_daily_emission_max_points,
        enabled=settings.promo_enabled,
    )


@router.post("/{code_id}/revoke", response_model=PromoCodeRow)
async def revoke_code(
    code_id: int, mod: SuperAdminUser, sm: SessionmakerDep, request: Request
) -> PromoCodeRow:
    settings = get_settings()
    row = await promo_service.revoke(
        sm, code_id=code_id, moderator_id=mod.id, moderator_ip=client_ip(request, settings)
    )
    return _row(row, datetime.now(UTC))
