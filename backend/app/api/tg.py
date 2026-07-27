"""D-73: Telegram-фолбэк кода входа — выдача тикета (pre-auth) + вебхук бота. Тонкий слой,
логика в services/tg_code_service.py. Вебхук всегда отвечает 200 (иначе Telegram ретраит)."""

from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import Window, client_ip, enforce
from app.schemas.auth import TgTicketIn, TgTicketOut
from app.services import analytics, tg_code_service

router = APIRouter(tags=["tg"])
_settings = get_settings()
_log = logging.getLogger(__name__)


@router.post("/auth/telegram-ticket", response_model=TgTicketOut)
async def telegram_ticket(
    body: TgTicketIn, request: Request, redis: RedisDep, sm: SessionmakerDep
) -> TgTicketOut:
    # Pre-auth эндпоинт: per-IP окно (как /auth/request-code) поверх пер-телефонных гвардов сервиса.
    ip = client_ip(request, _settings)
    await enforce(
        redis,
        [
            Window(
                f"rl:tgticket:ip:{ip}",
                _settings.auth_reqcode_ip_per_window,
                _settings.auth_reqcode_ip_window_sec,
            )
        ],
    )
    deep_link, expires_in = await tg_code_service.issue_ticket(redis, _settings, body.phone)
    async with sm() as s, s.begin():
        analytics.emit(s, "tg_ticket_issued")  # D-60: без телефона/тикета в событии
    return TgTicketOut(deep_link=deep_link, expires_in=expires_in)


@router.post("/tg/webhook/{path_secret}")
async def tg_webhook(
    path_secret: str, request: Request, redis: RedisDep, sm: SessionmakerDep
) -> dict[str, bool]:
    s = _settings
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not (
        s.telegram_code_fallback_enabled
        and s.tg_webhook_path_secret
        and s.tg_webhook_header_secret
        and hmac.compare_digest(path_secret, s.tg_webhook_path_secret)
        and hmac.compare_digest(header, s.tg_webhook_header_secret)
    ):
        raise HTTPException(status_code=404)  # не раскрываем существование вебхука
    try:
        update = await request.json()
    except ValueError:
        return {"ok": True}
    if not isinstance(update, dict):
        return {"ok": True}
    try:
        event = await tg_code_service.handle_update(redis, s, update)
    except Exception:
        # Содержимое апдейта не логируем (телефон/код); Telegram получает 200 и не ретраит.
        _log.exception("tg webhook handler failed")
        return {"ok": True}
    if event:
        async with sm() as session, session.begin():
            analytics.emit(session, event)
    return {"ok": True}
