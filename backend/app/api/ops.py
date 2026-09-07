"""D-74: эксплуатационные эндпоинты — композитный health для UptimeRobot + дамп логов из Loki.
Тонкий слой; логика в services/ops_service.py."""

from __future__ import annotations

import logging
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse

from app.api.deps import RedisDep, SessionmakerDep, SuperAdminUser
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, client_ip, enforce
from app.core.security import decode_access_claims
from app.models.user import User
from app.services import admin_account_service, ops_service

router = APIRouter(tags=["meta"])
_log = logging.getLogger("swap.ops")
_settings = get_settings()


async def _is_moderator(
    # СВОЯ короткоживущая сессия из фабрики, а НЕ request-scoped `Depends(get_session)`
    # (ревью правок 2026-08-20, M-3). Request-scoped соединение держится до КОНЦА запроса — а
    # запрос здесь теперь может простоять до 16с в ожидании single-flight плюс до 5с самих проб.
    # Пул движка дефолтный (5 + 10 overflow = 15 соединений на весь API), окно 6/60 на IP: с трёх
    # адресов хватает 18 параллельных вызовов с любым валидным токеном, чтобы выбрать пул и
    # положить ВЕСЬ API. Соединение нужно ровно на один `session.get` — отпускаем сразу.
    sm: SessionmakerDep,
    authorization: Annotated[str | None, Header()] = None,
) -> bool:
    """Best-effort проверка модератора для `/health/deep` (security review 2026-08-19, M-12):
    эндпоинт обязан остаться публичным ради UptimeRobot, но детали — `checks`/`balances`
    (включая остаток кредитов fashn — число, которым и калибруют cost-DoS) — нет. Любая проблема
    с токеном → False, НЕ 401: анонимный вызов молча получает урезанное тело, а не отказ."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return False  # анонимный путь — до БД вообще не доходим
    try:
        user_id, tv = decode_access_claims(authorization[7:].strip())
    except jwt.InvalidTokenError:
        return False
    async with sm() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_moderator or user.deleted_at is not None:
            return False
        # D-139 (draft), R-33: отозванная (bump tv) или отключённая учётка не читает
        # `checks`/`balances`. Второй фактор здесь по-прежнему не требуется (M-12, best-effort).
        if tv is not None and tv != user.token_version:
            return False
        return not await admin_account_service.is_disabled(session, user_id)


# HEAD обязателен: аптайм-мониторы (UptimeRobot на бесплатном тарифе — по умолчанию) шлют HEAD,
# а FastAPI-роут `@get` его НЕ подхватывает автоматически (в отличие от голого Starlette) и
# отвечает 405 — монитор при этом вечно «Ongoing: 405 Method Not Allowed». Тело для HEAD сервер
# отбросит сам, статус-код (200/503) — единственное, что монитору и нужно.
@router.api_route("/health/deep", methods=["GET", "HEAD"])
async def health_deep(
    request: Request,
    redis: RedisDep,
    sm: SessionmakerDep,
    response: Response,
    is_mod: Annotated[bool, Depends(_is_moderator)],
) -> dict[str, object]:
    """Одна точка для аптайм-монитора (бесплатный UptimeRobot = один монитор на всё): 200 = живо,
    503 = что-то лежит ИЛИ скоро ляжет; что именно — в теле. Кроме инфраструктуры (БД, Valkey,
    лендинг, админка) проверяет AI-контур: KZ-туннель, Anthropic (канарейка) и остаток кредитов
    fashn. Публичный, но лёгкий: инфра-пробы кэшируются 20с, AI — 300с (+ single-flight в
    `ops_service._ai_health` на холодном кэше).

    Рейт-лимит per-IP и урезанное тело для анонимных вызовов — security review 2026-08-19
    (H-2/M-12): без лимита шторм запросов бил напрямую по платному Anthropic-вызову внутри AI-
    пробы, а без гейта на деталях остаток кредитов fashn и состояние платежей мог прочитать
    кто угодно. Статус-код остаётся публичным — это всё, что нужно монитору.

    ⚠️ 200 НЕ значит «все чеки зелёные»: свежая недоступность заграничного хоста (Telegram,
    fashn, Anthropic) держится в грейсе 15 минут и краснит монитор только если не проходит
    (`_SOFT_CHECKS` в ops_service). В теле такой чек всё равно виден как `unreachable` — при
    ручном разборе смотреть `checks`, а не только код."""
    # Лимит НЕ имеет права уронить сам health-чек. `enforce` ходит в Valkey, а исключения Redis
    # никаким глобальным хендлером не покрыты (`core/errors.py` знает только AppError и валидацию)
    # — без этой обёртки лежащий Valkey превращал бы честный 503 с `checks.valkey = "fail"` в
    # непрозрачный 500, то есть ручка теряла способность назвать причину ровно в тот момент,
    # когда причина появилась. `RateLimited` — наш AppError, он пролетает наружу как задумано.
    try:
        await enforce(redis, [Window(f"rl:healthdeep:{client_ip(request, _settings)}", 6, 60)])
    except AppError:
        raise
    except Exception:  # noqa: BLE001 — Valkey недоступен: пропускаем лимит, пробы сами покраснеют
        _log.warning("health/deep: rate-limit недоступен (Valkey?), пропускаем окно")
    ok, checks, balances = await ops_service.deep_health(redis, sm, _settings)
    response.status_code = 200 if ok else 503
    if not is_mod:
        return {"status": "ok" if ok else "degraded"}
    return {"status": "ok" if ok else "degraded", "checks": checks, "balances": balances}


@router.get("/admin/logs/services", response_model=list[str])
async def logs_services(
    _mod: SuperAdminUser, frm: str | None = None, to: str | None = None
) -> list[str]:
    """Какие значения метки `service` есть в Loki за период (дефолт — последний час).

    D-139, R-42: супер-only (как и дамп ниже) — список меток описывает контейнеры хоста.

    Без неё дамп по сервису на проде был неюзабелен: Coolify пишет в метку ID контейнера, а не
    имя сервиса, поэтому `?service=backend` молча отдавал пустой файл с кодом 200 (разбор логов
    2026-08-18). Сначала смотрим, что есть, потом качаем.
    """
    _, frm_dt, to_dt = ops_service.parse_dump_params("all", frm, to)
    await ops_service.loki_ready(_settings)
    return await ops_service.list_log_services(_settings, frm_dt, to_dt)


@router.get("/admin/logs/dump")
async def logs_dump(
    _mod: SuperAdminUser,
    service: str = "all",
    frm: str | None = None,
    to: str | None = None,
) -> StreamingResponse:
    """Скачиваемый дамп логов за период (дефолт — последний час). Время — ISO-8601 (`frm`/`to`).

    D-139, R-42: только супер-админ (`ADMIN_USER_ID`). Loki отдаёт логи ВСЕХ контейнеров хоста,
    включая чужие проекты (D-87) — приглашённому оператору CRM с ключом этого не показываем.

    `service` — `all` либо ПОДСТРОКА значения метки. Фиксированного списка имён здесь больше
    нет: он обещал `backend | worker | landing`, а на проде работало только `postgres` —
    остальные метки Coolify заполняет ID контейнера. Что доступно сейчас, показывает
    `GET /admin/logs/services`.
    """
    svc, frm_dt, to_dt = ops_service.parse_dump_params(service, frm, to)
    await ops_service.loki_ready(_settings)  # 502 сейчас, а не обрыв посреди стрима
    fname = f"swap-logs_{svc}_{frm_dt:%Y%m%d-%H%M}_{to_dt:%Y%m%d-%H%M}.txt"
    return StreamingResponse(
        ops_service.dump_logs(_settings, svc, frm_dt, to_dt),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
