"""Bug #1: канал доставки логов с мобильного приложения (альфа-минимум).

APK в проде нем: Metro-логов нет, внешний crash-репортер (Sentry US) = трансграничная передача ПД
(152-ФЗ) — не берём. Вместо этого мобилка шлёт JS-краши/ошибки сюда, а бэк пишет их своим логгером
(`swap.client`) → они видны в обычных логах Coolify рядом с серверными.

Безопасность: только авторизованные (CurrentUser), жёсткий per-user rate-limit (антифлуд/шум),
батч ограничен и по числу событий, и по суммарному объёму; всё содержимое запроса (включая
`app_version`/`platform`) интерпретируется как ДАННЫЕ — логируется, никуда не подставляется.
"""

from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, RedisDep
from app.core.ratelimit import Window, enforce

router = APIRouter(tags=["client-logs"])
_log = logging.getLogger("swap.client")

_MAX_EVENTS = 20  # за один POST

# Сколько символов ОДНОГО события доезжает в лог. Это же число — входной кап схемы ниже: что
# ручка приняла, то и записано, второй (невидимой снаружи) обрезки больше нет.
#
# Было 500 и стоило часов разбора. 02.09.2026 на проде у живого пользователя падало всё дерево:
# `useNavigation()` бросает прямо в рендере, когда навигационного контекста нет, а содержимое
# шторки @gorhom/bottom-sheet физически рендерится СНАРУЖИ навигатора. Клиент прислал стек
# целиком, но в лог от него легли восемь верхних кадров — по ним два разных места в коде
# выглядели одинаково правдоподобно, и виновника нашли перебором истории, а не чтением лога.
# Ровно тот случай, ради которого канал и заводили.
#
# Почему это не дыра: 4000 — кап, с которым клиент шлёт (`mobile/src/lib/clientLog.ts`), и кап,
# который ручка принимала и раньше. Больше байт в неё не входит, изменилось только то, сколько
# из принятого доживает до строки лога.
_MAX_MSG = 4000

# Потолок на ВЕСЬ батч. Кап одного события сам по себе не ограничивает ничего: _MAX_EVENTS × 4000
# = 80k символов на POST, а при антифлуде 30 POST/час это 2.4 МБ лога в час с одного аккаунта —
# больше того, из-за чего в `core/logging_setup.py` заводили шумовой пол. Бюджет оставляет батч
# примерно там же, где он был при капе 500 (20 × 500 = 10k), и при этом даёт фатальному событию
# доехать целиком: три полных стека на POST, дальше — счётчик отброшенных.
_MAX_BATCH_CHARS = 12_000

_LEVELS = {"error": logging.ERROR, "warn": logging.WARNING, "info": logging.INFO}

# Метаданные клиента — тоже ДАННЫЕ: `app_version`/`platform` приходят из тела запроса и уходят
# в строку лога. Без чистки 40 символов с `\n` внутри дорисовывают в лог поддельные строки, а
# читают этот лог глазами (и отдают наружу через `GET /admin/logs/dump`).
_META_UNSAFE = re.compile(r"[^A-Za-z0-9._+@:-]")


def _meta(value: str | None) -> str:
    """Чистим, а не отвергаем: 422 на кривой версии сборки стоил бы всего батча крашей."""
    return _META_UNSAFE.sub("_", value) if value else "?"


class ClientLogEvent(BaseModel):
    level: str = Field(pattern="^(error|warn|info)$")
    msg: str = Field(min_length=1, max_length=_MAX_MSG)
    at: str | None = Field(default=None, max_length=40)  # ISO-время устройства (необязательно)


class ClientLogsIn(BaseModel):
    events: list[ClientLogEvent] = Field(min_length=1, max_length=_MAX_EVENTS)
    app_version: str | None = Field(default=None, max_length=40)
    platform: str | None = Field(default=None, max_length=20)  # android / ios


@router.post("/client-logs", status_code=204, response_class=Response)
async def ingest_client_logs(body: ClientLogsIn, user: CurrentUser, redis: RedisDep) -> Response:
    # Антифлуд: щедро для честного крашлупа, тесно для спамера (30 POST'ов/час на юзера).
    await enforce(redis, [Window(f"rl:clientlog:{user.id}", 30, 3600)])
    meta = f"user={user.id} v={_meta(body.app_version)} {_meta(body.platform)}"
    budget = _MAX_BATCH_CHARS
    dropped = 0
    for ev in body.events:
        if budget <= 0:
            dropped += 1
            continue
        # Режем ДО схлопывания переносов: « ⏎ » втрое длиннее «\n», и обрезка после замены
        # съедала бы хвост тем сильнее, чем плотнее в сообщении переносы — то есть ровно у
        # стектрейсов.
        line = ev.msg[:_MAX_MSG].replace("\n", " ⏎ ")[:budget]
        budget -= len(line)
        _log.log(_LEVELS.get(ev.level, logging.INFO), "[client %s] %s", meta, line)
    if dropped:
        # Не молча: иначе «в логе три строки» неотличимо от «клиент прислал три события».
        _log.warning("[client %s] batch budget exhausted, %d event(s) dropped", meta, dropped)
    return Response(status_code=204)
