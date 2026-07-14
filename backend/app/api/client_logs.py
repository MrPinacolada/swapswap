"""Bug #1: канал доставки логов с мобильного приложения (альфа-минимум).

APK в проде нем: Metro-логов нет, внешний crash-репортер (Sentry US) = трансграничная передача ПД
(152-ФЗ) — не берём. Вместо этого мобилка шлёт JS-краши/ошибки сюда, а бэк пишет их своим логгером
(`swap.client`) → они видны в обычных логах Coolify рядом с серверными.

Безопасность: только авторизованные (CurrentUser), жёсткий per-user rate-limit (антифлуд/шум),
сообщения обрезаются, интерпретируются как ДАННЫЕ (только логируются, никуда не подставляются).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, RedisDep
from app.core.ratelimit import Window, enforce

router = APIRouter(tags=["client-logs"])
_log = logging.getLogger("swap.client")

_MAX_EVENTS = 20  # за один POST
_MAX_MSG = 500  # символов на сообщение (стектрейсы режутся — верх самое ценное)


class ClientLogEvent(BaseModel):
    level: str = Field(pattern="^(error|warn|info)$")
    msg: str = Field(min_length=1, max_length=4000)  # входной кап; логируем первые _MAX_MSG
    at: str | None = Field(default=None, max_length=40)  # ISO-время устройства (необязательно)


class ClientLogsIn(BaseModel):
    events: list[ClientLogEvent] = Field(min_length=1, max_length=_MAX_EVENTS)
    app_version: str | None = Field(default=None, max_length=40)
    platform: str | None = Field(default=None, max_length=20)  # android / ios


@router.post("/client-logs", status_code=204, response_class=Response)
async def ingest_client_logs(
    body: ClientLogsIn, user: CurrentUser, redis: RedisDep
) -> Response:
    # Антифлуд: щедро для честного крашлупа, тесно для спамера (30 POST'ов/час на юзера).
    await enforce(redis, [Window(f"rl:clientlog:{user.id}", 30, 3600)])
    meta = f"user={user.id} v={body.app_version or '?'} {body.platform or '?'}"
    for ev in body.events:
        line = ev.msg.replace("\n", " ⏎ ")[:_MAX_MSG]
        if ev.level == "error":
            _log.error("[client %s] %s", meta, line)
        elif ev.level == "warn":
            _log.warning("[client %s] %s", meta, line)
        else:
            _log.info("[client %s] %s", meta, line)
    return Response(status_code=204)
