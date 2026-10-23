"""Telegram-вебхук: D-73 (OTP-фолбэк кода входа) + D-55 PR-B2 (линковка/платежи бота).

Один вебхук на бота — апдейт диспетчеризуется по payload-неймспейсу: link_*/команды/callback →
tg_bot_service, otp_*/contact → tg_code_service. Дедуп update_id — внутри сервисов (общий
неймспейс tg:update:*, каждый апдейт обрабатывает ровно один сервис). Вебхук всегда отвечает
200 (иначе Telegram ретраит)."""

from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import Window, client_ip, enforce
from app.schemas.auth import TgTicketIn, TgTicketOut
from app.services import analytics, tg_bot_service, tg_code_service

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
                _settings.auth_tgticket_ip_per_window,
                _settings.auth_tgticket_ip_window_sec,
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
    # Гейт — только секреты (PR-B2): линковка/платежи бота живут независимо от флага
    # OTP-фолбэка; сам OTP-флоу дополнительно закрыт telegram_code_fallback_enabled ниже.
    # Байты, а не строки (security 10-19 L-1): `compare_digest` на не-ASCII строке бросает
    # `TypeError`, и путь `/tg/webhook/%C3%A9` давал 500 вместо 404.
    if not (
        s.tg_webhook_path_secret
        and s.tg_webhook_header_secret
        and hmac.compare_digest(path_secret.encode(), s.tg_webhook_path_secret.encode())
        and hmac.compare_digest(header.encode(), s.tg_webhook_header_secret.encode())
    ):
        raise HTTPException(status_code=404)  # не раскрываем существование вебхука
    try:
        update = await request.json()
    except ValueError:
        return {"ok": True}
    if not isinstance(update, dict):
        return {"ok": True}
    event: str | None = None
    try:
        handled, event = await tg_bot_service.handle_update(redis, sm, s, update)
        if not handled and s.telegram_code_fallback_enabled:
            event = await tg_code_service.handle_update(redis, s, update)
    except Exception:
        # Содержимое апдейта не логируем (телефон/код); Telegram получает 200 и не ретраит.
        _log.exception("tg webhook handler failed")
        return {"ok": True}
    if event:
        async with sm() as session, session.begin():
            analytics.emit(session, event)
    return {"ok": True}
