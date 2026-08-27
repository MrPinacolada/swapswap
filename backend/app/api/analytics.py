"""D-60: клиентский канал аналитики (мобилка → analytics_events).

Транспортный шаблон — client_logs.py (JWT + Valkey rate-limit + батчи), хранилище — существующая
таблица analytics_events через analytics.emit() (анти-ПД guard срабатывает автоматически).

Контракт (BA-gate):
- Структурная невалидность (не client:-префикс, кривой батч) → 422 на весь запрос.
- Бизнес-невалидность ОДНОГО события (тип не в allowlist, screen/target не из enum, незнакомый
  schema_v, ПД-ключ в props) → тихий дроп именно этого события + warn-лог + 204 для батча:
  мобилка живёт отдельным релизным циклом (старый APK не должен ронять весь батч).
- Идемпотентность: client_event_id + Valkey SET NX EX 48h (паттерн D-26 M-1) — ретрай после
  потерянного ответа не задваивает KPI-события (критично для client:session_end).
- item_id/deal_id от клиента НЕ принимаются (вектор подмены entity-ref в анонимном потоке).
- session_id считает СЕРВЕР из bearer (sha256[:16], закрывает carry-over S9+); launch_id (uuid
  на cold start) приходит от клиента как граница «эпизода приложения» — не ПД.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import BearerToken, CurrentUser, RedisDep, SessionDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import Window, client_ip, enforce
from app.services import acquisition_service, analytics

router = APIRouter(tags=["analytics"])
_log = logging.getLogger("swap.client")

_MAX_EVENTS = 50
_DEDUP_TTL = 48 * 3600  # at-least-once доставка с клиента → 48ч окна dedup достаточно


class ClientEventIn(BaseModel):
    # Структурный уровень: только client:-префикс и разумная форма (иначе 422 на батч).
    type: str = Field(pattern=r"^client:[a-z0-9_]{1,40}$")
    client_event_id: str = Field(min_length=8, max_length=64)
    at: str | None = Field(default=None, max_length=40)  # ISO-время устройства (не используется
    # для бакетов — created_at ставит сервер; хранится только как отладочный prop)
    props: dict[str, Any] | None = None


class AnalyticsBatchIn(BaseModel):
    events: list[ClientEventIn] = Field(min_length=1, max_length=_MAX_EVENTS)
    launch_id: str = Field(min_length=8, max_length=64)  # uuid эпизода приложения (BA-gate)
    platform: str | None = Field(default=None, max_length=20)


def _rejected_value(ev: ClientEventIn, reason: str) -> str:
    """Что именно не понравилось — короткой безопасной строкой для лога.

    Берём ТОЛЬКО поля из allowlist'ов (имя экрана, цель тапа, тип события, версия схемы): это
    служебные идентификаторы, не ПД. Непечатаемые символы схлопываем и режем длину — значение
    пришло от клиента, а логи выдаются наружу ручкой /admin/logs/dump (дисциплина D-60).
    """
    props = ev.props or {}
    raw = {
        "unknown_screen": props.get("screen"),
        "unknown_tap_target": props.get("target"),
        "unknown_event_type": ev.type,
        "unsupported_schema_v": props.get("schema_v"),
    }.get(reason)
    return "".join(c if c.isprintable() else " " for c in str(raw))[:40]


def _validate_event(ev: ClientEventIn) -> str | None:
    """Бизнес-уровень: причина дропа или None (событие валидно)."""
    if ev.type not in analytics.CLIENT_EVENT_ALLOWLIST:
        return "unknown_event_type"
    props = ev.props or {}
    schema_v = props.get("schema_v", 1)
    if schema_v not in analytics.CLIENT_SCHEMA_V_SUPPORTED:
        return "unsupported_schema_v"
    if ev.type == "client:screen_view" and props.get("screen") not in analytics.CLIENT_SCREENS:
        return "unknown_screen"
    if ev.type == "client:tap" and props.get("target") not in analytics.CLIENT_TAP_TARGETS:
        return "unknown_tap_target"
    return None


@router.post("/analytics/batch", status_code=204, response_class=Response)
async def ingest_batch(
    body: AnalyticsBatchIn,
    user: CurrentUser,
    token: BearerToken,
    session: SessionDep,
    redis: RedisDep,
) -> Response:
    # Свайпы бёрстовые, но клиент батчит (~10s + background-flush) → 60 POST/час за глаза.
    await enforce(redis, [Window(f"rl:analytics:{user.id}", 60, 3600)])
    sid = analytics.session_hash(token)
    # Платформа — только из allowlist: поле раньше не валидировалось никак, и произвольная
    # строка до 20 символов молча ложилась в props каждого события. Теперь оно же кормит
    # отчётную колонку users.last_platform — мусор туда пускать нельзя (BA-гейт 2026-08-27).
    platform = body.platform if body.platform in ("android", "ios") else None
    platform_changed = False
    if platform is not None and user.last_platform != platform:
        # user и session делят один объект сессии (get_current_user берёт тот же get_session),
        # поэтому это мутация уже загруженного ORM-объекта, не отдельный UPDATE. Пишем только
        # при СМЕНЕ значения: до 60 батчей/час на юзера, слепой апдейт горячей users — шум.
        user.last_platform = platform
        platform_changed = True
    accepted = 0
    for ev in body.events:
        reason = _validate_event(ev)
        if reason is not None:
            # Печатаем и САМО отвергнутое значение, иначе дроп неотлаживаем: «unknown_screen»
            # без имени экрана жил незамеченным, пока список не разъехался с навигацией по
            # целой фиче (D-66, найдено 2026-08-01). Значение приходит от клиента, поэтому
            # чистится как в pickup: переносы строк дорисовали бы в дамп фальшивую строку лога.
            _log.warning(
                "[analytics user=%s] drop %s: %s (%s)",
                user.id,
                ev.type,
                reason,
                _rejected_value(ev, reason),
            )
            continue
        # Идемпотентность ретраев: первый видевший client_event_id выигрывает.
        fresh = await redis.set(
            f"analytics:dedup:{ev.client_event_id}", "1", ex=_DEDUP_TTL, nx=True
        )
        if not fresh:
            continue
        props: dict[str, Any] = {
            **{k: v for k, v in (ev.props or {}).items() if k != "schema_v"},
            "launch_id": body.launch_id,
        }
        if platform:
            props["platform"] = platform
        try:
            analytics.emit(session, ev.type, session_id=sid, props=props)
        except ValueError:
            # ПД-ключ в props от старого/кривого клиента — дроп события, не 500 (guard fail-loud
            # остаётся для серверных вызовов, где ПД-ключ = баг кода).
            _log.warning("[analytics user=%s] drop %s: pd_key_in_props", user.id, ev.type)
            continue
        accepted += 1
    if accepted or platform_changed:
        # platform_changed без единого принятого события — тоже коммит: иначе смена платформы
        # тихо терялась бы на батче, целиком отсеянном allowlist'ом старого APK.
        await session.commit()
    return Response(status_code=204)


class AcquisitionIn(BaseModel):
    """UTM клика «скачать» на лендинге (мост «реклама → регистрация», см. acquisition_service).
    Все поля опциональны: клик без меток тоже интересен как «органика с лендинга»."""

    utm_source: str | None = Field(default=None, max_length=64)
    utm_medium: str | None = Field(default=None, max_length=64)
    utm_campaign: str | None = Field(default=None, max_length=64)
    utm_content: str | None = Field(default=None, max_length=64)
    platform: str | None = Field(default=None, max_length=32)


@router.post("/analytics/acquisition", status_code=204, response_class=Response)
async def acquisition(
    body: AcquisitionIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> Response:
    """Публичный (pre-auth: юзера ещё нет). Rate-limit по IP — от мусорных вставок."""
    ip = client_ip(request, get_settings())
    await enforce(redis, [Window(key=f"rl:acq:{ip}", limit=30, window_sec=60)])
    await acquisition_service.record_click(
        sm,
        ip=ip,
        utm_source=body.utm_source,
        utm_medium=body.utm_medium,
        utm_campaign=body.utm_campaign,
        utm_content=body.utm_content,
        platform=body.platform,
    )
    return Response(status_code=204)
