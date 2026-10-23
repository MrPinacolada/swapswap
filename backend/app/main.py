"""FastAPI app: CORS, unified error handlers, routers, lifespan.

Routers are thin (CLAUDE.md §3); business logic lives in app/services.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import admin as admin_api
from app.api import admin_access as admin_access_api
from app.api import admin_accounts as admin_accounts_api
from app.api import admin_analytics as admin_analytics_api
from app.api import admin_autopost as admin_autopost_api
from app.api import admin_fashion as admin_fashion_api
from app.api import admin_money as admin_money_api
from app.api import admin_money_report as admin_money_report_api
from app.api import admin_mood as admin_mood_api
from app.api import admin_moodboard as admin_moodboard_api
from app.api import admin_promo as admin_promo_api
from app.api import admin_promo_campaigns as admin_promo_campaigns_api
from app.api import admin_shop as admin_shop_api
from app.api import admin_stylist as admin_stylist_api
from app.api import analytics as analytics_api
from app.api import app_version as app_version_api
from app.api import auth as auth_api
from app.api import billing as billing_api
from app.api import billing_site as billing_site_api
from app.api import categories as categories_api
from app.api import client_logs as client_logs_api
from app.api import deals as deals_api
from app.api import entitlements as entitlements_api
from app.api import events as events_api
from app.api import favorites as favorites_api
from app.api import feedback as feedback_api
from app.api import fit as fit_api
from app.api import geo as geo_api
from app.api import items as items_api
from app.api import legal as legal_api
from app.api import moodboard as moodboard_api
from app.api import onboarding2 as onboarding2_api
from app.api import ops as ops_api
from app.api import pickup as pickup_api
from app.api import points as points_api
from app.api import post_looks as post_looks_api
from app.api import promo as promo_api
from app.api import push as push_api
from app.api import referrals as referrals_api
from app.api import shop as shop_api
from app.api import stars as stars_api
from app.api import style as style_api
from app.api import stylist as stylist_api
from app.api import swipes as swipes_api
from app.api import tg as tg_api
from app.api import today as today_api
from app.api import tryon as tryon_api
from app.api import tryon_saved as tryon_saved_api
from app.api import users as users_api
from app.api import vision as vision_api
from app.api import wardrobe as wardrobe_api
from app.api import ws as ws_api
from app.core.config import Settings, get_settings
from app.core.db import engine
from app.core.errors import register_error_handlers
from app.core.logging_setup import setup_logging
from app.core.redis import redis
from app.core.security import dummy_hash
from app.services import legal_service, push, push_service
from app.ws.manager import manager

settings = get_settings()
setup_logging()  # app-логгеры («swap.*») до этого падали в root-дефолт → INFO терялся

_log = logging.getLogger("swap.startup")
_heartbeat_log = logging.getLogger("swap.heartbeat")

# Аптайм считаем по МОНОТОННЫМ часам, а не по wall-clock: перевод времени и рывок NTP не должны
# рисовать в логе отрицательный или скакнувший аптайм — именно по нему и различают перезапуск.
# Момент импорта модуля = момент старта процесса (uvicorn импортирует `app.main` при загрузке).
_PROCESS_STARTED_AT = time.monotonic()

# Хартбит: одна строка в минуту. Аудит прод-логов 2026-09-01 нашёл за 12 суток восемь окон полной
# тишины API (8.5 / 10.3 / 10.4 / 14.3 / 17.1 / 17.2 / 36.2 / 45.1 минуты), и установить причину
# было НЕЧЕМ. Postgres в те же минуты исправно писал checkpoint каждые 5 минут, ARQ крутил кроны
# без пауз — молчал именно контейнер API. Дальше две независимые проверки разошлись и обе оказались
# недоказуемы: версия «API замерзал» (но в пяти окнах из восьми перезапуска не было, процесс
# продолжил писать сам) против версии «логи потерялись по пути promtail → Loki» (в окно 27.08 попал
# штатный деплой ВМЕСТЕ с выводом alembic и graceful shutdown, чего при зависании быть не могло).
#
# Различить их нечем по построению: ВСЕ регулярные строки API рождаются от ВХОДЯЩИХ запросов —
# 1470 строк `health ai:` = ровно 1470 строк `HEAD /health/deep` от внешнего UptimeRobot. Нет
# запросов — нет строк, и «сервис лёг» выглядит в логе идентично «строки не доехали».
#
# Собственный тик разводит эти случаи однозначно:
#   тик идёт сквозь окно                → процесс жив, потерялась ДОСТАВКА логов;
#   тик оборвался и возобновился        → вставал процесс;
#   тик есть, но аптайм сбросился в 0   → между строками был перезапуск.
# Аптайм в строке — вся ценность фичи: он читается по ОДНОЙ строке, без сверки с соседними.
#
# Цена осознанная: 1440 строк в сутки, порядка 100 КБ. Это дороже всего трафика аптайм-монитора и
# всё равно копейки — ровно та цена, которой покупается различимость «встал» и «не доехало».
_HEARTBEAT_INTERVAL_SEC = 60.0


async def _heartbeat(interval_sec: float = _HEARTBEAT_INTERVAL_SEC) -> None:
    """Пишет `heartbeat uptime=<секунды>` раз в `interval_sec`, пока задачу не отменят.

    Интервал — аргумент со значением по умолчанию, а НЕ поле `Settings`: соседние величины того же
    рода живут константами модуля (`_LADDER_DEADLINE_SEC` в moderation_service, `_MIN_SECRET_LEN` в
    logging_setup, `_FANOUT_CHANNEL` в ws/manager), а в `Settings` у нас попадает то, что реально
    крутят на деплое из Coolify. Период тика снаружи крутить незачем, зато аргумент даёт тестам
    миллисекунды вместо ожидания реальной минуты — и не плодит ещё одну переменную окружения.
    """
    while True:
        try:
            # Сон ПЕРВЫМ: старт и так пишет свои строки (`providers:`, `push:`), дублировать их
            # тиком с нулевым аптаймом незачем. Он же — единственный источник ритма цикла.
            await asyncio.sleep(interval_sec)
            _heartbeat_log.info("heartbeat uptime=%ds", int(time.monotonic() - _PROCESS_STARTED_AT))
        except asyncio.CancelledError:
            # Пробрасываем, не глотаем: проглоченная отмена оставит `await heartbeat` в lifespan
            # висеть навсегда, и shutdown — ровно то место, ради наблюдаемости которого всё это и
            # заводилось, — превратится в зависший контейнер.
            raise
        except Exception:  # noqa: BLE001 — диагностический тик не имеет права уронить приложение
            # Второй `suppress` не перестраховка: если сломан сам путь логирования (фильтр
            # `_RedactSecrets` висит на своём хендлере, отвалился хендлер), то и попытка
            # пожаловаться в лог упадёт — а цикл обязан пережить и это.
            with contextlib.suppress(Exception):
                _heartbeat_log.warning("heartbeat: тик упал, цикл продолжается", exc_info=True)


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
    # D-139 R-18: dummy-хеш для неизвестного логина считается один раз на процесс (~150 мс
    # scrypt). Греем здесь, в потоке, а не в первом `authenticate` — там он считался синхронно
    # в event loop и на 150 мс замораживал все запросы (ревью 14 N-5).
    await asyncio.to_thread(dummy_hash)
    manager.set_publisher(redis)
    fanout = asyncio.create_task(manager.run_fanout(redis))
    # Тик живости процесса — см. блок про аудит логов 2026-09-01 над `_heartbeat`. Имя задаём
    # явно: если задача всё же переживёт shutdown, предупреждение asyncio назовёт её по имени.
    heartbeat = asyncio.create_task(_heartbeat(), name="heartbeat")
    try:
        yield
    finally:
        # Отменяем обе сразу, ждём по очереди: так вторая сворачивается параллельно ожиданию
        # первой, а не после него.
        fanout.cancel()
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await fanout
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat
        await push_service.aclose_providers()
        await engine.dispose()


def docs_routes(s: Settings) -> dict[str, str | None]:
    """Маршруты автодокументации FastAPI: в проде их нет.

    По умолчанию FastAPI вешает `/docs`, `/redoc` и `/openapi.json` на каждый запуск, и в проде
    полная схема API — ручки с полями, кодами ошибок и admin-путями — была открыта любому
    без авторизации (сверка спеки 2026-09-30). Секретов в ней нет, но это готовая карта для
    перебора. Сравнению схем офлайн это не мешает: `app.openapi()` строит схему и без маршрута.
    """
    if s.is_prod:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


_docs = docs_routes(settings)
app = FastAPI(
    title="SWAP API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=_docs["docs_url"],
    redoc_url=_docs["redoc_url"],
    openapi_url=_docs["openapi_url"],
)

# D-182, security M-2: потолок тела `POST /moodboard/application/photos` до разбора multipart.
# Добавляется ПЕРВЫМ, то есть оказывается самым внутренним из своих: снаружи у него проверка
# Host и CORS — лендинг на другом origin прочитает 413, а не немой сетевой отказ.
app.add_middleware(moodboard_api.PhotoBodyLimitMiddleware)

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
app.include_router(promo_api.router)  # D-151: погашение промокода (за PROMO_ENABLED)
app.include_router(users_api.router)
app.include_router(categories_api.router)
app.include_router(items_api.router)
app.include_router(swipes_api.router)
app.include_router(favorites_api.router)
app.include_router(feedback_api.router)  # D-72: «Написать нам» (alpha bug/wish channel)
app.include_router(pickup_api.router)  # D-78: публичная форма заявки на вывоз (без auth)
app.include_router(referrals_api.router)  # D-132: приглашения (две ручки публичные, без auth)
app.include_router(wardrobe_api.router)  # D-66: personal wardrobe (behind WARDROBE_ENABLED)
app.include_router(shop_api.router)  # D-0.36: SWAP Shop — товары магазинов (за SHOP_FEED_ENABLED)
app.include_router(vision_api.router)  # D-67: stateless photo auto-detect (feed + wardrobe)
app.include_router(tryon_api.router)
app.include_router(billing_api.router)  # D-55: пакеты примерок (ЮKassa)
app.include_router(billing_site_api.router)  # волна 6: оплата на сайте `/pay`
app.include_router(deals_api.router)
app.include_router(events_api.router)
app.include_router(events_api.admin_router)
app.include_router(admin_api.router)
app.include_router(admin_analytics_api.router)  # D-60: раздел «Аналитика» в CRM
app.include_router(admin_money_api.router)  # D-138 (draft): «Деньги» — таблицы ввода + CSV
app.include_router(admin_money_report_api.router)  # D-138 (draft): «Деньги» — сводка и «Фичи»
app.include_router(admin_accounts_api.router)  # D-139 (draft): инвайты + именные учётки CRM
app.include_router(admin_shop_api.router)  # D-0.36: раздел «Магазины» в CRM (08-ui-final §3)
app.include_router(admin_promo_api.router)  # D-151: промокоды на баллы (только супер-админ)
app.include_router(admin_promo_campaigns_api.router)  # D-166: промокоды для листовок
app.include_router(admin_autopost_api.router)  # D-175/D-176: автопостинг в Telegram-канал
app.include_router(admin_fashion_api.router)  # D-181: мода в образе дня (§17)
app.include_router(moodboard_api.router)  # D-182: анкета «Твой мудборд» (без auth, кука swap_mb)
app.include_router(admin_moodboard_api.router)  # D-182: CRM «Мудборд» → «Анкеты» (только чтение)
app.include_router(admin_stylist_api.router)  # SWAP 2.0, волна 4: жалобы на ответы Нити
app.include_router(admin_mood_api.router)  # SWAP 2.0, волна 5: жалобы на коллаж мудборда
app.include_router(admin_access_api.router)  # волна 6: доступ на 30 дней в CRM
app.include_router(post_looks_api.router)  # D-175: образ из канала для приложения
app.include_router(analytics_api.router)  # D-60: клиентский канал событий (мобилка)
app.include_router(geo_api.router)
app.include_router(legal_api.router)
app.include_router(app_version_api.router)  # «Вышла новая версия» → магазин (обе платформы)
app.include_router(push_api.router)
app.include_router(client_logs_api.router)
app.include_router(ops_api.router)  # D-74: /health/deep (UptimeRobot) + /admin/logs/dump (Loki)
app.include_router(tg_api.router)  # D-73: Telegram-фолбэк кода входа
app.include_router(ws_api.router)
app.include_router(entitlements_api.router)  # SWAP 2.0, волна 0: тариф и допуски (за NEW_ACCENT)
app.include_router(onboarding2_api.router)  # SWAP 2.0, волна 1: онбординг (за NEW_ACCENT)
app.include_router(fit_api.router)  # SWAP 2.0, волна 1: мерки и дата рождения (за NEW_ACCENT)
app.include_router(stars_api.router)  # SWAP 2.0, волна 3: звёзды (за NEW_ACCENT)
app.include_router(style_api.router)  # SWAP 2.0, волна 3: мудборд и профиль (за NEW_ACCENT)
app.include_router(style_api.images)  # картинки анкеты: публичные, без ПД
app.include_router(stylist_api.router)  # SWAP 2.0, волна 4: Нить (за NEW_ACCENT)
app.include_router(tryon_saved_api.router)  # SWAP 2.0, волна 3: примерка одной вещи фоном
app.include_router(today_api.router)  # SWAP 2.0, волна 1: «Сегодня» (за NEW_ACCENT)
