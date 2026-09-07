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

Плюс две ПУБЛИЧНЫЕ ручки без JWT, живущие по тем же правилам ответа (204, тихий дроп):
`/analytics/acquisition` (клик «скачать» на лендинге) и `/analytics/public-batch` (pre-auth
телеметрия трёх экранов входа, P3 в marketing/ads/2026-09-07-plan/code-fixes.md §3.2).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import BearerToken, CurrentUser, RedisDep, SessionDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import RateLimited, Window, client_ip, enforce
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


# Значение prop, непригодное для поиска в allowlist-frozenset (dict/list — unhashable).
# Подставляется вместо него: в allowlist'ах его нет никогда, поэтому событие честно дропается.
_NOT_A_KEY = object()


def _key(v: Any) -> Any:
    """props-значение как ключ allowlist'а.

    ⚠️ security review 2026-09-07: `props.get("screen") not in FROZENSET` роняет
    `TypeError: unhashable type` на любом `{"screen": {}}` / `{"screen": []}` — то есть телом
    из двух строк, БЕЗ токена, на публичной `/analytics/public-batch` получался 500 с полным
    трейсбэком в лог (а логи выдаются наружу `/admin/logs/dump`). Приводим к «заведомо не из
    allowlist» вместо падения: непримитив от клиента — это дроп события, а не отказ ручки.
    """
    return v if isinstance(v, str | int | float | bool | None) else _NOT_A_KEY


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
    # `_key` — не косметика: без него dict/list в props роняет ручку 500-й (см. докстринг).
    schema_v = _key(props.get("schema_v", 1))
    if schema_v not in analytics.CLIENT_SCHEMA_V_SUPPORTED:
        return "unsupported_schema_v"
    if ev.type == "client:screen_view":
        if _key(props.get("screen")) not in analytics.CLIENT_SCREENS:
            return "unknown_screen"
    if ev.type == "client:tap" and _key(props.get("target")) not in analytics.CLIENT_TAP_TARGETS:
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
    # P2.1: у фразы и клик-идентификатора свои потолки (128/16, BA A1-FR-02). Обрезка молчаливая
    # и делается в сервисе (`clip`), а не здесь: `max_length` в Pydantic дал бы 422, то есть
    # аналитика уронила бы скачивание. Потолки ниже - только антифлуд на размер тела.
    utm_term: str | None = Field(default=None, max_length=512)
    click_id: str | None = Field(default=None, max_length=512)
    # Имя параметра, из которого взят `click_id` (yclid | gclid | vk_clickid). Незнакомое имя
    # сервис дропает вместе со значением - молча, ответ 204.
    click_id_kind: str | None = Field(default=None, max_length=64)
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
        utm_term=body.utm_term,
        click_id=body.click_id,
        click_id_kind=body.click_id_kind,
        platform=body.platform,
    )
    return Response(status_code=204)


# ── P3: pre-auth телеметрия отдельным ПУБЛИЧНЫМ каналом (code-fixes.md §3.2) ─────────────────
#
# Зачем отдельный канал, а не «снять гард в мобильном flush()»: очередь, накопленная до логина,
# уехала бы первым батчем ПОСЛЕ логина, под JWT уже другого человека, и серверный
# `session_id = sha256(token)` приписал бы чужой pre-auth-эпизод этому аккаунту. На общем
# телефоне или после logout это прямая приписка чужого поведения (BA A3-FR-01). Гард в
# `telemetry.ts` остаётся дословно.
#
# Что ручка даёт: единственное число «поставила, открыла, до ввода номера не дошла». Сегодня
# этот шаг не измеряется ничем, а на дешёвом install-трафике теряется там больше всего.
#
# Класс риска - публичная ручка ЗАПИСИ в аналитику, поэтому поверхность сужена по всем осям:
# два типа событий, три экрана, фиксированный словарь props, батч ≤ 10, два уровня лимитов,
# отдельный неймспейс дедупа. Остаточный риск - искажение доли отвала pre-auth: не деньги и не
# ПД, но `security-reviewer` смотрит дифф до выката (A3-AC-09).
_MAX_PUBLIC_EVENTS = 10
# Не более 10 ПРИНЯТЫХ событий на один запуск в сутки: pre-auth путь - три экрана, больше
# десятка событий там взяться неоткуда. Число - допущение (A3-FR-06), правится по факту.
_PUBLIC_LAUNCH_DAILY = 10


class PublicAnalyticsBatchIn(BaseModel):
    """Форма - копия AnalyticsBatchIn, но с батчем вдесятеро меньше."""

    events: list[ClientEventIn] = Field(min_length=1, max_length=_MAX_PUBLIC_EVENTS)
    # Формат ЗАКРЫТ, в отличие от авторизованного батча (security review 2026-09-07): `launch_id`
    # — единственное свободное значение, которое неаутентифицированный клиент кладёт в `props`
    # (JSONB, потом читается людьми в CRM). Клиент шлёт uuid v4, тесты — `launch-…`; и то и другое
    # укладывается в этот набор символов, поэтому потолок «что вообще может доехать» ставится
    # даром. Строгий uuid не берём: 422 на весь батч за формат — цена выше пользы.
    launch_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    platform: str | None = Field(default=None, max_length=20)


def _validate_public_event(ev: ClientEventIn) -> str | None:
    """Бизнес-уровень публичного канала: причина дропа или None.

    Строже авторизованного, и намеренно: там незнакомое значение - это старый APK, здесь -
    это кто угодно.
    """
    if ev.type not in analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST:
        return "unknown_event_type"
    props = ev.props or {}
    extra = set(props) - analytics.CLIENT_PREAUTH_PROP_KEYS
    if extra:
        # Дроп СОБЫТИЯ, а не вычистка ключа (A3-FR-05): вычистка означала бы, что мы приняли
        # строку от клиента, которого не понимаем.
        return "unknown_prop_key"
    if _key(props.get("platform")) not in (None, "android", "ios"):
        return "unknown_platform"
    if ev.type == "client:screen_view":
        if _key(props.get("screen")) not in analytics.CLIENT_PREAUTH_SCREENS:
            return "unknown_screen"
    elif "screen" in props:
        # `screen` осмыслен только у screen_view; у app_open он был бы способом протащить
        # произвольное значение в отчёт по экранам.
        return "unknown_prop_key"
    return None


@router.post("/analytics/public-batch", status_code=204, response_class=Response)
async def ingest_public_batch(
    body: PublicAnalyticsBatchIn, request: Request, session: SessionDep, redis: RedisDep
) -> Response:
    """Публичный (pre-auth: токена ещё нет). Всегда 204 при структурно валидном теле.

    Идентификация - ТОЛЬКО `launch_id` (uuid одного холодного старта). Ни device id, ни чего-либо
    стабильного, IP в строку не пишется - он проходит только через rate-limit, как у
    `/analytics/acquisition` (A3-FR-03).

    `session_id = sha256(launch_id)[:16]`, а не NULL: строки с `session_id` чистятся по
    365-дневной политике, а агрегатные без него живут вечно - вечный анонимный поток был бы
    лишним вопросом к legal. Плюс события одного запуска склеиваются между собой без нового
    идентификатора.
    """
    settings = get_settings()
    ip = client_ip(request, settings)
    # Зеркало действующего `rl:acq` по IP. ⚠️ Мобильный трафик сидит за CGNAT оператора, поэтому
    # лимит по IP может резать живых людей: считать 429 на этой ручке и через сутки после выката
    # поправить порог по факту, а не оставлять назначенным один раз (A3-FR-06).
    await enforce(redis, [Window(key=f"rl:pubanalytics:{ip}", limit=30, window_sec=60)])
    # Третий уровень, ГЛОБАЛЬНЫЙ (security review 2026-09-07). Два предыдущих обходятся ротацией:
    # `launch_id` выбирает сам клиент, адрес стоит копейки — то есть общего потолка на запись у
    # ручки без токена не было вовсе. Проверка стоит ПЕРЕД циклом и списывается ПОСЛЕ него (тот же
    # контракт «отказ не стоит бюджета», что у `enforce` и глобального капа заявок).
    # Упёрлись — тихий дроп батча и 204, не 429: 429 научил бы клиент ретраить.
    global_key = f"analytics:pubglobal:{datetime.now(UTC):%Y%m%d}"
    spent = await redis.get(global_key)
    if (int(spent) if spent is not None else 0) >= settings.public_analytics_global_per_day:
        _log.warning("[analytics public] drop batch: global_daily_cap")
        return Response(status_code=204)
    sid = analytics.launch_hash(body.launch_id)
    platform = body.platform if body.platform in ("android", "ios") else None
    accepted = 0
    for ev in body.events:
        reason = _validate_public_event(ev)
        if reason is not None:
            # `launch_id` в лог не пишем: он и есть идентификатор эпизода. Печатаем тип и
            # причину - этого хватает, чтобы отличить старый клиент от заливки мусора.
            _log.warning("[analytics public] drop %s: %s", ev.type, reason)
            continue
        fresh = await redis.set(
            # Отдельный неймспейс (A3-FR-08): публичный поток не должен иметь возможности
            # влиять на дедуп авторизованного даже теоретически.
            f"analytics:pubdedup:{ev.client_event_id}",
            "1",
            ex=_DEDUP_TTL,
            nx=True,
        )
        if not fresh:
            continue
        # Суточная квота на ЗАПУСК — по ПРИНЯТЫМ событиям, не по запросам: иначе один launch_id
        # заливал бы по десять событий каждым запросом. Стоит ПОСЛЕ дедупа, чтобы сетевой ретрай
        # того же батча не съедал бюджет запуска. Лишнее — тихий дроп, а не 429: отказом мы бы
        # научили клиент ретраить то, что и так избыточно (A3-FR-06).
        try:
            await enforce(
                redis,
                [
                    Window(
                        key=f"rl:pubanalytics:launch:{sid}",
                        limit=_PUBLIC_LAUNCH_DAILY,
                        window_sec=86_400,
                    )
                ],
            )
        except RateLimited:
            _log.warning("[analytics public] drop %s: launch_daily_cap", ev.type)
            continue
        # props собираются ЗАНОВО из разрешённых ключей, а не копируются с фильтром: в
        # публичном канале «что не запрещено» и «что разрешено» обязаны быть одним списком.
        props: dict[str, Any] = {"launch_id": body.launch_id}
        screen = (ev.props or {}).get("screen")
        if screen is not None:
            props["screen"] = screen
        # Батч авторитетнее события (как в /analytics/batch), но платформа из props не
        # теряется, если клиент прислал её только там.
        event_platform = (ev.props or {}).get("platform")
        if platform or event_platform:
            props["platform"] = platform or event_platform
        try:
            analytics.emit(session, ev.type, session_id=sid, props=props)
        except ValueError:
            _log.warning("[analytics public] drop %s: pd_key_in_props", ev.type)
            continue
        accepted += 1
    if accepted:
        # Общий бюджет списывается ровно на принятые события — отбитые allowlist'ом и дедупом
        # строк не создают, значит и бюджета не стоят. TTL с запасом на сутки: ключ дневной.
        pipe = redis.pipeline(transaction=False)
        pipe.incrby(global_key, accepted)
        pipe.expire(global_key, 2 * 86_400)
        await pipe.execute()
        await session.commit()
    return Response(status_code=204)
