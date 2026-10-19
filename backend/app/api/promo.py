"""D-151: погашение промокода пользователем. Тонкий роутер над `services/promo_service.py`.

Порядок: выключатель (503) → блок/окна попыток (429) → погашение. Любой содержательный отказ —
единый 400 `promo_invalid`, и он же +1 к счётчику неудач (после порога — блок на сутки).
Введённый код не логируется: `_app_error` пишет только путь и код ошибки, тело запроса в логи не
попадает нигде (обработчик 422 пишет только `loc`/`type`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import ActiveUser, RedisDep, SessionmakerDep, require_darom_enabled
from app.core.config import get_settings
from app.core.ratelimit import client_ip, enforce_promo_attempt, record_promo_failure
from app.schemas.promo import PromoRedeemIn, PromoRedeemOut
from app.services import promo_service

# SWAP 2.0 (волна 0, §1.1): весь роутер — линия Даром, `DAROM_ENABLED=false` → 404.
router = APIRouter(prefix="/promo", tags=["promo"], dependencies=[Depends(require_darom_enabled)])


@router.post("/redeem", response_model=PromoRedeemOut)
async def redeem(
    body: PromoRedeemIn,
    user: ActiveUser,
    sm: SessionmakerDep,
    redis: RedisDep,
    request: Request,
) -> PromoRedeemOut:
    settings = get_settings()
    if not settings.promo_enabled or not settings.promo_code_hmac_key:
        raise promo_service.PromoDisabled()
    await enforce_promo_attempt(redis, settings, user_id=user.id, ip=client_ip(request, settings))
    try:
        result = await promo_service.redeem(sm, settings, user_id=user.id, raw_code=body.code)
    except promo_service.PromoInvalid:
        await record_promo_failure(redis, settings, user_id=user.id)
        raise
    return PromoRedeemOut(points=result.points, balance=result.balance)
