"""D-74: эксплуатационные эндпоинты — композитный health для UptimeRobot + дамп логов из Loki.
Тонкий слой; логика в services/ops_service.py."""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import StreamingResponse

from app.api.deps import ModeratorUser, RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.services import ops_service

router = APIRouter(tags=["meta"])
_settings = get_settings()


# HEAD обязателен: аптайм-мониторы (UptimeRobot на бесплатном тарифе — по умолчанию) шлют HEAD,
# а FastAPI-роут `@get` его НЕ подхватывает автоматически (в отличие от голого Starlette) и
# отвечает 405 — монитор при этом вечно «Ongoing: 405 Method Not Allowed». Тело для HEAD сервер
# отбросит сам, статус-код (200/503) — единственное, что монитору и нужно.
@router.api_route("/health/deep", methods=["GET", "HEAD"])
async def health_deep(
    redis: RedisDep, sm: SessionmakerDep, response: Response
) -> dict[str, object]:
    """Одна точка для аптайм-монитора (бесплатный UptimeRobot = один монитор на всё): 200 = живо,
    503 = что-то лежит ИЛИ скоро ляжет; что именно — в теле. Кроме инфраструктуры (БД, Valkey,
    лендинг, админка) проверяет AI-контур: KZ-туннель, Anthropic (канарейка) и остаток кредитов
    fashn. Публичный, но лёгкий: инфра-пробы кэшируются 20с, AI — 300с.

    ⚠️ 200 НЕ значит «все чеки зелёные»: свежая недоступность заграничного хоста (Telegram,
    fashn, Anthropic) держится в грейсе 15 минут и краснит монитор только если не проходит
    (`_SOFT_CHECKS` в ops_service). В теле такой чек всё равно виден как `unreachable` — при
    ручном разборе смотреть `checks`, а не только код."""
    ok, checks, balances = await ops_service.deep_health(redis, sm, _settings)
    response.status_code = 200 if ok else 503
    return {"status": "ok" if ok else "degraded", "checks": checks, "balances": balances}


@router.get("/admin/logs/dump")
async def logs_dump(
    _mod: ModeratorUser,
    service: str = "all",
    frm: str | None = None,
    to: str | None = None,
) -> StreamingResponse:
    """Скачиваемый дамп логов за период (дефолт — последний час). `service`: all | backend |
    worker | landing | admin | postgres | valkey. Время — ISO-8601 (`frm`/`to`)."""
    svc, frm_dt, to_dt = ops_service.parse_dump_params(service, frm, to)
    await ops_service.loki_ready(_settings)  # 502 сейчас, а не обрыв посреди стрима
    fname = f"swap-logs_{svc}_{frm_dt:%Y%m%d-%H%M}_{to_dt:%Y%m%d-%H%M}.txt"
    return StreamingResponse(
        ops_service.dump_logs(_settings, svc, frm_dt, to_dt),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
