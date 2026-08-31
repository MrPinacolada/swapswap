"""FastAPI app: CORS, unified error handlers, routers, lifespan.

Routers are thin (CLAUDE.md §3); business logic lives in app/services.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import admin as admin_api
from app.api import admin_analytics as admin_analytics_api
from app.api import analytics as analytics_api
from app.api import app_version as app_version_api
from app.api import auth as auth_api
from app.api import billing as billing_api
from app.api import categories as categories_api
from app.api import client_logs as client_logs_api
from app.api import deals as deals_api
from app.api import events as events_api
from app.api import favorites as favorites_api
from app.api import feedback as feedback_api
from app.api import geo as geo_api
from app.api import items as items_api
from app.api import legal as legal_api
from app.api import ops as ops_api
from app.api import pickup as pickup_api
from app.api import points as points_api
from app.api import push as push_api
from app.api import swipes as swipes_api
from app.api import tg as tg_api
from app.api import tryon as tryon_api
from app.api import users as users_api
from app.api import vision as vision_api
from app.api import wardrobe as wardrobe_api
from app.api import ws as ws_api
from app.core.config import get_settings
from app.core.db import engine
from app.core.errors import register_error_handlers
from app.core.logging_setup import setup_logging
from app.core.redis import redis
from app.services import legal_service, push, push_service
from app.ws.manager import manager

settings = get_settings()
setup_logging()  # app-логгеры («swap.*») до этого падали в root-дефолт → INFO терялся

_log = logging.getLogger("swap.startup")


def _check_consent_version() -> None:
    """D-124: сверить версию, которую пришлёт клиент, с той, которую ждёт сервер.

    Клиент не хранит версию согласий в сборке — `mobile/src/store/consent.ts:pickVersion` берёт её
    у ПЕРВОГО документа из `GET /legal/documents` (первый — по алфавиту, то есть
    `community-rules.md`). Сервер сравнивает присланное с `settings.consent_version` строго и
    отвечает 422 «Обновите приложение», а обновление не помогает: версия читается из документов.
    Разъехались — вход закрыт ВСЕМ, и существующим, и новым.

    Ровно это едва не уехало 27.08: `CONSENT_VERSION` подняли до 1.1, шапку документа оставили на
    1.0. Поймали разбором перед выкатом.

    Почему проверки в CI мало. Тест в `test_consent.py`, который сверяет ту же пару, работает там,
    где `CONSENT_VERSION` в окружении НЕТ, — то есть видит дефолт из `config.py`. А `Settings` идёт
    без `env_prefix`, так что одна переменная `CONSENT_VERSION=1.1`, выставленная в Coolify, меняет
    ответ сервера, не трогая ни одного файла в репозитории: тест остаётся зелёным, вход — запертым.
    Единственное место, где видна фактическая пара, — старт процесса с боевым окружением.

    ⚠️ ТОЛЬКО ЛОГ, НЕ `raise`. Падение на старте роняет контейнер целиком: вместо запертого экрана
    согласий получаем мёртвый бэкенд, то есть чинить будем то же самое, но без API. Ошибка в логе
    и так видна — ERROR при старте в Loki не теряется.
    """
    docs = legal_service.list_documents()
    if not docs:
        _log.error(
            "СОГЛАСИЯ: список юр-документов ПУСТ — клиенту неоткуда взять версию, "
            "экран согласий станет непроходимым для всех, включая новые регистрации"
        )
        return
    client_version = docs[0].version
    if client_version != settings.consent_version:
        _log.error(
            "СОГЛАСИЯ РАЗЪЕХАЛИСЬ: клиент пришлёт версию %r (первый документ — %r), а сервер ждёт "
            "%r. Экран согласий НЕПРОХОДИМ для всех, включая новые регистрации: сервер ответит "
            "422 consent_version_mismatch, а обновление приложения не поможет — версия читается "
            "из документов. Чинить: привести CONSENT_VERSION и шапку документа к одному значению.",
            client_version,
            docs[0].slug,
            settings.consent_version,
        )


def _log_push_state() -> None:
    """Одна строка в логе о том, в каком состоянии пуши. Пишется на КАЖДОМ старте, потому что
    Coolify задаёт переменные по ресурсам отдельно, и «у бэкенда есть, у воркера нет» —
    состояние, которое иначе не видно ниоткуда: `/health/deep` живёт в API-процессе и про
    воркер не знает, а фанаут молчит по построению.

    Отдельно предупреждаем про `PUSH_COPY_MODE=data`: в этом режиме конверт уходит без текста,
    а уведомление РИСУЕТ СИСТЕМА, не наш JS. На Android фоновое data-only сообщение до JS не
    доходит вовсе (`ExpoHandlingDelegate.handleNotification`: в фоне слушатели не зовутся, а
    без title/text уведомление не показывается), на iOS `content-available` без
    `UIBackgroundModes` система приложению не отдаёт. То есть доставка идёт, а человек не видит
    ничего — и по метрикам всё зелёное."""
    s = get_settings()
    _push_log = logging.getLogger("swap.push")
    _push_log.info(
        "push: provider=%s copy_mode=%s quiet=%s fcm=%s apns=%s",
        s.push_provider,
        s.push_copy_mode,
        f"{s.push_quiet_start_hour}-{s.push_quiet_end_hour}" if s.push_quiet_enabled else "off",
        push.fcm_credentials_error(s) or "ok",
        push.apns_credentials_error(s) or "ok",
    )
    if s.push_provider == "live" and s.push_copy_mode == "data":
        _push_log.warning(
            "push: PUSH_COPY_MODE=data — уведомления НЕ БУДУТ ВИДНЫ ни на Android, ни на iOS "
            "(конверт без title/body система не рисует). Ставь PUSH_COPY_MODE=alert."
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    # Route WS delivery through the Valkey fanout so worker-originated events (item:moderated, deal
    # timeouts) reach the socket held by THIS web process. run_fanout() subscribes for the lifetime
    # of the app. (Tests use httpx.ASGITransport, which skips lifespan → send_to_user stays in
    # process there, so the WS tests need no Valkey.)
    _check_consent_version()
    _log_push_state()
    manager.set_publisher(redis)
    fanout = asyncio.create_task(manager.run_fanout(redis))
    try:
        yield
    finally:
        fanout.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await fanout
        await push_service.aclose_providers()
        await engine.dispose()


app = FastAPI(title="SWAP API", version="0.1.0", lifespan=lifespan)

# QS-L2 (B-65): Host-header allowlist. ["*"] (dev default) is a no-op; prod sets real hosts.
if settings.trusted_hosts != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)


# GET+HEAD: платформенные пробы (Coolify/Docker) и аптайм-мониторы часто ходят HEAD'ом, а
# FastAPI-роут `@get` отвечает на него 405 — см. комментарий в api/ops.py.
@app.api_route("/health", methods=["GET", "HEAD"], tags=["meta"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_api.router)
app.include_router(points_api.router)
app.include_router(users_api.router)
app.include_router(categories_api.router)
app.include_router(items_api.router)
app.include_router(swipes_api.router)
app.include_router(favorites_api.router)
app.include_router(feedback_api.router)  # D-72: «Написать нам» (alpha bug/wish channel)
app.include_router(pickup_api.router)  # D-78: публичная форма заявки на вывоз (без auth)
app.include_router(wardrobe_api.router)  # D-66: personal wardrobe (behind WARDROBE_ENABLED)
app.include_router(vision_api.router)  # D-67: stateless photo auto-detect (feed + wardrobe)
app.include_router(tryon_api.router)
app.include_router(billing_api.router)  # D-55: пакеты примерок (ЮKassa)
app.include_router(deals_api.router)
app.include_router(events_api.router)
app.include_router(events_api.admin_router)
app.include_router(admin_api.router)
app.include_router(admin_analytics_api.router)  # D-60: раздел «Аналитика» в CRM
app.include_router(analytics_api.router)  # D-60: клиентский канал событий (мобилка)
app.include_router(geo_api.router)
app.include_router(legal_api.router)
app.include_router(app_version_api.router)  # «Вышла новая версия» → магазин (обе платформы)
app.include_router(push_api.router)
app.include_router(client_logs_api.router)
app.include_router(ops_api.router)  # D-74: /health/deep (UptimeRobot) + /admin/logs/dump (Loki)
app.include_router(tg_api.router)  # D-73: Telegram-фолбэк кода входа
app.include_router(ws_api.router)
