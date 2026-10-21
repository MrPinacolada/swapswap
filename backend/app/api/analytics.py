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
- D-183 (оба ключа заданы): строка несёт человека (`actor_id` из JWT, только сервер), ссылку на
  запуск (`launch_ref`, не сам `launch_id`) и `episode_id` — в колонках, `session_id` NULL, props —
  плоские скаляры с именами ключей `[a-z_]` (≤ 12 ключей) и по схеме своего типа
  (`analytics.CLIENT_PROP_SCHEMAS`, волна 2: незнакомый ключ вырезается со счётом в drop-логе,
  неверный тип или значение вне перечисления роняют событие); суточные потолки на человека;
  pre-auth строки запуска связываются с ним только после входа по коду. Без ключей всё как
  раньше, кроме схем типов, заведённых с D-183; старые клиенты (без `episode_id` и
  `schema_version`) принимаются в обоих режимах.

Плюс две ПУБЛИЧНЫЕ ручки без JWT, живущие по тем же правилам ответа (204, тихий дроп):
`/analytics/acquisition` (клик «скачать» на лендинге) и `/analytics/public-batch` (pre-auth
телеметрия трёх экранов входа, P3 в marketing/ads/2026-09-07-plan/code-fixes.md §3.2).
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from redis.asyncio import Redis
from sqlalchemy import String, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import BearerToken, CurrentUser, RedisDep, SessionDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import RateLimited, Window, client_ip, enforce, enforce_fixed, ip_bucket
from app.models.analytics_event import AnalyticsEvent
from app.models.user import ADMIN_PHONE_PREFIX, User
from app.services import acquisition_service, analytics
from app.services.quota_hits import msk_today

router = APIRouter(tags=["analytics"])
_log = logging.getLogger("swap.client")

_MAX_EVENTS = 50
_DEDUP_TTL = 48 * 3600  # at-least-once доставка с клиента → 48ч окна dedup достаточно


#: D-183: формат идентификаторов запуска и захода (security 12.10). Клиент шлёт uuid v4, тесты —
#: `launch-…`; и то и другое в набор укладывается. Значение уезжает в колонку и в ключ Valkey —
#: произвольная строка там не нужна.
_CLIENT_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class ClientEventIn(BaseModel):
    # Структурный уровень: только client:-префикс и разумная форма (иначе 422 на батч).
    type: str = Field(pattern=r"^client:[a-z0-9_]{1,40}$")
    client_event_id: str = Field(min_length=8, max_length=64)
    at: str | None = Field(default=None, max_length=40)  # ISO-время устройства. Для бакетов не
    # используется — created_at ставит сервер; D-183: в строке с человеком ложится в `client_at`
    # (порядок внутри захода), без человека выбрасывается, как раньше.
    props: dict[str, Any] | None = None
    # D-183: заход (выход на передний план → уход в фон), новый на каждый заход. Старые клиенты
    # поля не шлют — это норма, строка пишется без эпизода.
    episode_id: str | None = Field(default=None, pattern=_CLIENT_ID_PATTERN)


class AnalyticsBatchIn(BaseModel):
    events: list[ClientEventIn] = Field(min_length=1, max_length=_MAX_EVENTS)
    # uuid холодного старта (BA-gate). D-183: формат закрыт — значение пишется в колонку строки
    # с человеком и в ключ связывания pre-auth.
    launch_id: str = Field(pattern=_CLIENT_ID_PATTERN)
    # D-183: версия контракта батча (новый клиент шлёт 2). Нет поля — старый клиент.
    schema_version: int | None = Field(default=None, ge=1, le=9)
    platform: str | None = Field(default=None, max_length=20)
    # D-161: сборка и OTA. Потолки длины с запасом, а проверка формы — мягкая (`_app_build`):
    # незнакомое значение значит «версию не пишем», а не 422 на весь батч событий. Иначе смена
    # политики runtimeVersion (например, на fingerprint-хэш) молча погасила бы ВСЮ аналитику.
    app_version: str | None = Field(default=None, max_length=64)
    update_id: str | None = Field(default=None, max_length=64)
    update_created_at: str | None = Field(default=None, max_length=40)


# runtimeVersion у нас = appVersion ('0.1.3'); UUID — формат updateId в expo-updates.
_APP_VERSION_RE = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,4}")
_UPDATE_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Раньше первого OTA проекта быть не может; дата из будущего — часы устройства или подделка.
_OTA_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


def _app_build(body: AnalyticsBatchIn) -> tuple[str, str | None, datetime | None] | None:
    """(версия сборки, id OTA, дата публикации OTA) или None, если версию брать неоткуда.

    Кривой `update_id` при нормальной версии даёт «встроенный бандл», а не отказ: версия сборки
    сама по себе ответ на вопрос владельца, OTA — уточнение. Дата без id OTA не пишется.
    """
    if body.app_version is None or not _APP_VERSION_RE.fullmatch(body.app_version):
        return None
    update_id = (body.update_id or "").lower()
    if not _UPDATE_ID_RE.fullmatch(update_id):
        return body.app_version, None, None
    created: datetime | None = None
    if body.update_created_at:
        try:
            created = datetime.fromisoformat(body.update_created_at)
        except ValueError:
            created = None
        if created is not None and (
            created.tzinfo is None
            or not _OTA_EPOCH <= created <= datetime.now(UTC) + timedelta(days=1)
        ):
            created = None
    return body.app_version, update_id, created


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
    # D-183: служебные имена строки (человек, заход, запуск, сессия) клиент в props не кладёт —
    # иначе в выгрузке рядом с настоящими колонками лежали бы их подделки.
    if analytics.CLIENT_RESERVED_PROP_KEYS & set(props):
        return "reserved_prop_key"
    # ПД-ключ роняет событие ДО схемы (волна 2): схема вырезает незнакомые ключи, и без этой
    # проверки ПД-ключ вырезался бы молча, а событие от кривого клиента принималось бы.
    if any(analytics.prop_key_forbidden(k) for k in props):
        return "pd_key_in_props"
    if analytics.prop_value_forbidden(props):
        return "sign_in_props"
    return None


# ── D-183: строки с человеком ────────────────────────────────────────────────────────────────
_LINK_WINDOW = timedelta(minutes=30)
_LINK_MAX_ROWS = 10
_LINK_TTL = 2 * 86_400
_CAP_TTL = 2 * 86_400
#: Значение ключа запуска «связывание закончено» (связали или вышло окно); до того в ключе лежит
#: время первого авторизованного батча запуска.
_LINK_DONE = "done"


def _actor_mode(user: User) -> bool:
    """Привязка включена и это не учётка CRM (`admin:%` — не человек приложения, D-138)."""
    return analytics.actor_enabled() and not (user.phone or "").startswith(ADMIN_PHONE_PREFIX)


def _link_key(launch_id: str) -> str:
    return f"analytics:prelink:{analytics.launch_hash(launch_id)}"


def _code_mark_key(preauth_sid: str) -> str:
    """Отметка «у запуска есть pre-auth строка экрана `Code`» (tester 12.10, LOW). Ключ — тот же
    хэш, что `session_id` pre-auth строк запуска: `launch_ref` при включённой привязке, голый
    sha256 запуска — до включения ключа (так строки, записанные до смены режима посреди запуска,
    связываются, как и раньше)."""
    return f"analytics:precode:{preauth_sid}"


#: Отметка живёт столько же, сколько строка годится для связывания (30 минут).
_CODE_MARK_TTL = int(_LINK_WINDOW.total_seconds())


async def _mark_linked(redis: Redis, launch_id: str) -> None:
    await redis.set(_link_key(launch_id), _LINK_DONE, ex=_LINK_TTL)


async def _preauth_rows(session: AsyncSession, sids: list[str]) -> list[Any]:
    """Не больше 10 самых свежих несвязанных pre-auth строк запуска не старше 30 минут."""
    result = await session.execute(
        select(AnalyticsEvent.id, AnalyticsEvent.event_type, AnalyticsEvent.props)
        .where(
            AnalyticsEvent.event_type.in_(analytics.CLIENT_PREAUTH_EVENT_ALLOWLIST),
            AnalyticsEvent.session_id.in_(sids),
            AnalyticsEvent.actor_id.is_(None),
            AnalyticsEvent.created_at >= func.now() - _LINK_WINDOW,
        )
        .order_by(AnalyticsEvent.created_at.desc(), AnalyticsEvent.id.desc())
        .limit(_LINK_MAX_ROWS)
    )
    return list(result.all())


async def _link_preauth(session: AsyncSession, redis: Redis, *, launch_id: str, actor: int) -> int:
    """Pre-auth связывание (security 12.10): строки публичного канала ЭТОГО запуска получают
    человека — один раз на запуск, только если в этом запуске был вход по коду (`screen_view`
    экрана `Code` среди строк), не старше 30 минут и не больше 10 самых свежих. Связанная строка
    теряет `session_id` и `launch_id` из props и получает колонки человека — то есть становится
    обычной строкой с человеком; запуск в ней — ссылка `analytics.launch_ref`, не открытый.

    Почему так узко: на общем телефоне или после выхода из аккаунта до входа по коду мог дойти
    другой человек; экран кода в этом же запуске — единственное, что говорит «это был он».

    Ключ запуска в Valkey (tester 12.10, №3): «связывание закончено» ставится ТОЛЬКО после
    успешной привязки (вызывающий, после коммита — `_mark_linked`) или когда у запуска вышло
    окно — 30 минут с его первого авторизованного батча. Раньше ключ ставился на первом же батче,
    и pre-auth события, доехавшие ПОЗЖЕ него (публичная очередь флашится своим таймером, ретраи),
    не связывались уже никогда. До того в ключе лежит время первого батча.

    Выборка из базы — только при отметке публичного канала «у запуска есть строка экрана `Code`»
    (`_code_mark_key`, волна 2, tester 12.10 LOW): без неё выборка шла на каждом авторизованном
    батче каждого запуска, пока открыто окно, хотя у вернувшегося с живой сессией экрана кода нет
    и быть не может. Цена теперь — один поход в Valkey (GET + EXISTS одним конвейером) на батч.

    Возвращает число связанных строк.
    """
    key = _link_key(launch_id)
    # Обе формы: строки, записанные до включения ключа, несут голый sha256 запуска.
    sids = sorted({analytics.preauth_session_id(launch_id), analytics.launch_hash(launch_id)})
    pipe = redis.pipeline(transaction=False)
    pipe.get(key)
    pipe.exists(*(_code_mark_key(sid) for sid in sids))
    state, marked = await pipe.execute()
    if state == _LINK_DONE:
        return 0
    now = datetime.now(UTC).timestamp()
    if state is None:
        # Первый авторизованный батч запуска: запоминаем, с какого момента считать окно.
        await redis.set(key, str(now), ex=_LINK_TTL, nx=True)
        first = now
    else:
        try:
            first = float(state)
        except ValueError:
            first = now
    actor_id = analytics.actor_id_for(actor)
    ref = analytics.launch_ref(launch_id)
    if actor_id is None or ref is None:
        return 0
    if now - first > _LINK_WINDOW.total_seconds():
        # Окно запуска вышло: строк моложе 30 минут, связанных с его входом, уже не будет.
        await redis.set(key, _LINK_DONE, ex=_LINK_TTL)
        return 0
    if not marked:
        # Экрана кода у запуска не было (или его строке больше 30 минут): связывать нечего, в
        # базу не ходим. Экран кода, доехавший позже, поставит отметку — следующий батч свяжет.
        return 0
    rows = await _preauth_rows(session, sids)
    code_seen = any(
        t == "client:screen_view" and (p or {}).get("screen") == "Code" for _id, t, p in rows
    )
    if not code_seen:
        return 0
    result = await session.execute(
        update(AnalyticsEvent)
        # `actor_id IS NULL` и в UPDATE: два параллельных батча запуска выбрали одни и те же
        # строки, второй (READ COMMITTED перепроверит условие на свежей версии) их не тронет.
        .where(AnalyticsEvent.id.in_([r[0] for r in rows]), AnalyticsEvent.actor_id.is_(None))
        .values(
            actor_id=actor_id,
            actor_kv=analytics.ACTOR_KV,
            launch_id=ref,
            session_id=None,
            # Сырой запуск в props был только у строк до включения ключа; у остальных — no-op.
            props=AnalyticsEvent.props.op("-", return_type=JSONB)(literal("launch_id", String)),
        )
    )
    # «Связали» в Valkey ставит вызывающий ПОСЛЕ коммита (`_mark_linked`): упади коммит — строки
    # остались без человека, и следующий батч запуска попробует снова.
    return int(getattr(result, "rowcount", 0) or 0)


async def _actor_caps(
    redis: Redis, *, actor_id: str, episodes: list[str], events: int
) -> tuple[set[str], int]:
    """Суточные потолки человека (UTC, фиксированное окно): какие НОВЫЕ эпизоды ещё влезают и
    сколько событий ещё можно принять из `events` кандидатов. Ключи — по `actor_id`, не по
    `user.id`: в Valkey не должно лежать «человек ↔ его эпизоды» в открытом виде.

    Событийный бюджет резервируется сразу на весь батч (INCRBY) — два параллельных батча не
    переберут потолок вдвоём; недобор от дропов ниже по циклу не возвращается (на потолке в
    тысячи событий это шум, а честный счёт стоил бы второго прохода)."""
    day = datetime.now(UTC).strftime("%Y%m%d")
    s = get_settings()
    ep_key = f"analytics:cap:ep:{actor_id}:{day}"
    ev_key = f"analytics:cap:ev:{actor_id}:{day}"
    allowed: set[str] = set()
    if episodes:
        known = await redis.smismember(ep_key, episodes)  # type: ignore[misc]
        fresh = [e for e, k in zip(episodes, known, strict=True) if not k]
        allowed = {e for e, k in zip(episodes, known, strict=True) if k}
        room = s.analytics_actor_episodes_per_day - int(await redis.scard(ep_key))  # type: ignore[misc]
        take = fresh[: max(room, 0)]
        if take:
            await redis.sadd(ep_key, *take)  # type: ignore[misc]
            await redis.expire(ep_key, _CAP_TTL)
        allowed |= set(take)
    total = int(await redis.incrby(ev_key, events)) if events else 0
    if events:
        await redis.expire(ev_key, _CAP_TTL)
    budget = max(0, min(events, s.analytics_actor_events_per_day - (total - events)))
    return allowed, budget


@router.post("/analytics/batch", status_code=204, response_class=Response)
async def ingest_batch(
    body: AnalyticsBatchIn,
    user: CurrentUser,
    token: BearerToken,
    session: SessionDep,
    redis: RedisDep,
) -> Response:
    # Клиент флашит не чаще раза в ~10 с, пока есть события: непрерывная сессия — до 360 POST/час.
    # Прежние 60 резали самых активных (прод 22.09: 29 отказов подряд, ~20 минут событий
    # потеряно), а Shop событий только добавит. 200 — ~33 минуты непрерывного свайпа в час;
    # потолок остаётся ради защиты от зацикленного клиента, не ради экономии (owner 2026-09-28).
    # Окно фиксированное (гейт 25.09): времена батчей под ключом с `user.id` рядом с
    # `analytics_events.created_at` связали бы `session_id` с человеком (D-60).
    await enforce_fixed(redis, [Window(f"rl:analytics:{user.id}", 200, 3600)])
    sid = analytics.session_hash(token)
    # Платформа — только из allowlist: поле раньше не валидировалось никак, и произвольная
    # строка до 20 символов молча ложилась в props каждого события. Теперь оно же кормит
    # отчётную колонку users.last_platform — мусор туда пускать нельзя (BA-гейт 2026-08-27).
    platform = body.platform if body.platform in ("android", "ios") else None
    user_changed = False
    if platform is not None and user.last_platform != platform:
        # user и session делят один объект сессии (get_current_user берёт тот же get_session),
        # поэтому это мутация уже загруженного ORM-объекта, не отдельный UPDATE. Пишем только
        # при СМЕНЕ значения: до 60 батчей/час на юзера, слепой апдейт горячей users — шум.
        user.last_platform = platform
        user_changed = True
    build = _app_build(body)
    if build is not None and (user.last_app_version, user.last_update_id) != build[:2]:
        # D-161: тот же принцип «только при смене», что у платформы выше.
        user.last_app_version, user.last_update_id, user.last_update_created_at = build
        user_changed = True
    today = msk_today()
    if user.last_app_seen_on != today:
        # Раз в сутки, и только дата — почему не время, см. комментарий у колонки (D-60).
        user.last_app_seen_on = today
        user_changed = True
    # D-183: строки с человеком. Человек — ТОЛЬКО из JWT (клиент прислать его не может: в схеме
    # события такого поля нет, а props проходят денилист и форму ниже). `launch_id` и
    # `episode_id` едут в колонки, `session_id` в строку не пишется вовсе.
    actor_on = _actor_mode(user)
    linked = 0
    allowed_episodes: set[str] = set()
    budget = len(body.events)
    if actor_on:
        actor_id = analytics.actor_id_for(user.id)
        assert actor_id is not None  # noqa: S101 — actor_on гарантирует ключ
        linked = await _link_preauth(session, redis, launch_id=body.launch_id, actor=user.id)
        episodes = sorted({ev.episode_id for ev in body.events if ev.episode_id})
        allowed_episodes, budget = await _actor_caps(
            redis, actor_id=actor_id, episodes=episodes, events=len(body.events)
        )
    accepted = 0
    stripped: Counter[str] = Counter()
    for ev in body.events:
        props: dict[str, Any] = {k: v for k, v in (ev.props or {}).items() if k != "schema_v"}
        if ev.type == "client:shop_swipe_left":
            # Гейт 25.09 (S-LOG × D-60): тот же `dwell_ms` до миллисекунды лежит в
            # `shop_interactions` рядом с `user_id`, а здесь рядом с `session_id` = `subid`.
            # Совпадение значений — ключ джойна псевдоним → человек. Режем при любом клиенте и
            # ДО схемы: значение, которое не ляжет в строку, не повод ронять событие.
            props.pop("dwell_ms", None)
        reason = _validate_event(ev)
        if reason is None:
            # Форма — первым эшелоном: кривое имя ключа или вложенная структура роняют событие.
            # При ЛЮБОМ режиме, не только с ключами D-183 (HR5 2026-10-19, data M-6 / surface
            # L-2): без ключей props старых типов шли без формы и потолка, а денилист ПД смотрит
            # только на верхний уровень — вложенный `{"x": {"phone": …}}` проходил.
            reason = analytics.actor_props_violation(props)
        if reason is None and (actor_on or ev.type in analytics.CLIENT_CLOSED_TYPES):
            # Волна 2: схема типа. Незнакомый ключ вырезается (счёт — в drop-логе ниже), неверный
            # тип или значение вне перечисления роняют событие.
            props, cut, reason = analytics.check_client_props(ev.type, props)
            if cut and reason is None:
                stripped[ev.type] += cut
        if reason is None and actor_on:
            reason = _actor_caps_violation(ev, allowed_episodes, budget)
            if reason is None:
                budget -= 1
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
        if not actor_on:
            # До D-183 (и без ключей): запуск — в props, как было.
            props["launch_id"] = body.launch_id
        if platform:
            props["platform"] = platform
        try:
            if actor_on:
                analytics.emit(
                    session,
                    ev.type,
                    props=props or None,
                    actor=user.id,
                    # В колонку ляжет `launch_ref` (emit считает его сам), не открытый запуск:
                    # тот лежит в props строк без ключей рядом со старым `subid` (H-1).
                    launch_id=body.launch_id,
                    episode_id=ev.episode_id,
                    schema_version=body.schema_version,
                    # Порядок действий внутри захода (весь батч ложится одним `created_at`);
                    # вне окна [now − 48 ч, now + 5 мин] — NULL, событие не дропается.
                    client_at=analytics.parse_client_at(ev.at),
                )
            else:
                analytics.emit(session, ev.type, session_id=sid, props=props)
        except ValueError:
            # ПД-ключ в props от старого/кривого клиента — дроп события, не 500 (guard fail-loud
            # остаётся для серверных вызовов, где ПД-ключ = баг кода).
            _log.warning("[analytics user=%s] drop %s: pd_key_in_props", user.id, ev.type)
            continue
        accepted += 1
    for etype, n in sorted(stripped.items()):
        # Счётчик, а не имена: имя ключа пришло от клиента и само могло бы нести данные (M-1).
        # Регулярный счёт по типу — сигнал, что клиент шлёт поле, о котором схема не знает.
        _log.warning("[analytics user=%s] strip %s: unknown_prop_keys x%d", user.id, etype, n)
    if accepted or user_changed or linked:
        # user_changed без единого принятого события — тоже коммит: иначе смена платформы или
        # версии тихо терялась бы на батче, целиком отсеянном allowlist'ом старого APK.
        await session.commit()
    if linked:
        await _mark_linked(redis, body.launch_id)  # только после коммита (tester 12.10, №3)
    return Response(status_code=204)


def _actor_caps_violation(ev: ClientEventIn, allowed_episodes: set[str], budget: int) -> str | None:
    """D-183: суточные потолки человека — заход сверх потолка заходов, событие сверх бюджета.
    Нарушение — дроп события в общий drop-лог, батч остаётся 204."""
    if ev.episode_id is not None and ev.episode_id not in allowed_episodes:
        return "actor_daily_episodes_cap"
    if budget <= 0:
        return "actor_daily_events_cap"
    return None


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
# Пороги канала (окно по подсети и суточная квота на запуск) живут в Settings, а не здесь:
# A3-FR-06 требует поправить их через сутки после выката по факту, а константа модуля означала бы
# релиз бэкенда ради одного числа (код-ревью 2026-09-07, L-2). См. `public_analytics_*`.


class PublicClientEventIn(ClientEventIn):
    """Событие ПУБЛИЧНОГО канала: та же форма, но с закрытыми множествами значений.

    Отдельный класс, а не ужесточение `ClientEventIn`, ровно по той причине, по которой
    security-review не стал трогать общую схему: авторизованный батч приходит от установленных
    APK разных возрастов, и 422 на весь батч из-за формата одного поля ломал бы старые сборки.
    Публичный канал появился одной OTA-правкой вместе с клиентом, который его наполняет, поэтому
    здесь можно требовать ровно то, что клиент и шлёт.
    """

    # M-6: `client_event_id` уезжает в ИМЯ ключа Valkey. Инъекции нет (ключи бинарно-безопасны,
    # префикс фиксирован), но пробелы и переводы строк в именах ключей мешают разбирать дампы.
    # Мобилка шлёт uuid v4 (36 символов) - в набор укладывается; строгий uuid не берём по той же
    # причине, что и у `launch_id` (422 на весь батч за формат дороже пользы).
    client_event_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    # M-2: потолок на размер полезной нагрузки события. Общего ограничения размера тела в
    # репозитории НЕТ (грепал `main.py`, `core/`: ни middleware, ни чтения `Content-Length`) -
    # это вопрос к конфигу прокси на edge (Coolify/Caddy `client_max_body_size`), и там его тоже
    # нет; здесь чинится только то, что чинится схемой. Зато чинится до парсинга бизнес-уровнем:
    # ключей не больше двух (allowlist и так `screen` + `platform`), значения - только строки не
    # длиннее 32 символов. То есть суммарная длина props ограничена десятками байт, а не
    # мегабайтами, и «10 событий по многомегабайтному props» перестаёт быть валидным телом.
    # Цена: непримитив в props (`{"screen": {}}`) теперь 422 на батч, а не тихий дроп события.
    # Для этого канала размен верный - клиент наш и шлёт ровно `{"screen": "<имя>"}`.
    props: dict[str, Annotated[str, StringConstraints(max_length=32)]] | None = Field(
        default=None, max_length=2
    )


class PublicAnalyticsBatchIn(BaseModel):
    """Форма - копия AnalyticsBatchIn, но с батчем вдесятеро меньше."""

    events: list[PublicClientEventIn] = Field(min_length=1, max_length=_MAX_PUBLIC_EVENTS)
    # Формат ЗАКРЫТ, в отличие от авторизованного батча (security review 2026-09-07): `launch_id`
    # — единственное свободное значение, которое неаутентифицированный клиент кладёт в `props`
    # (JSONB, потом читается людьми в CRM). Клиент шлёт uuid v4, тесты — `launch-…`; и то и другое
    # укладывается в этот набор символов, поэтому потолок «что вообще может доехать» ставится
    # даром. Строгий uuid не берём: 422 на весь батч за формат — цена выше пользы.
    launch_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    platform: str | None = Field(default=None, max_length=20)


def _validate_public_event(ev: PublicClientEventIn) -> str | None:
    """Бизнес-уровень публичного канала: причина дропа или None.

    Строже авторизованного, и намеренно: там незнакомое значение - это старый APK, здесь -
    это кто угодно. `_key` ниже после ужесточения схемы (props только строки) уже не нужен и
    оставлен вторым эшелоном: он стоит копейки, а H-1 показал, чего стоит его отсутствие.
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

    `session_id = sha256(launch_id)[:16]` (с D-183 при включённой привязке — `launch_ref`), а не
    NULL: строки с `session_id` чистятся по 365-дневной политике, а агрегатные без него живут
    вечно - вечный анонимный поток был бы лишним вопросом к legal. Плюс события одного запуска
    склеиваются между собой без нового идентификатора.
    """
    settings = get_settings()
    ip = client_ip(request, settings)
    # M-3: окно ключуется ПОДСЕТЬЮ (`ip_bucket`: /24 у IPv4, /64 у IPv6), а не точным адресом.
    # Точный адрес не является единицей измерения ни в одну сторону: арендованная /24 даёт 256
    # отдельных квот по цене одной машины, а в IPv6 провайдер выдаёт /64 целиком. Тот же приём,
    # что у реферальной формы (`rl:referral:net:day`), и по той же причине.
    # ⚠️ Обратная сторона - CGNAT: за одним выходом оператора сидит много живых людей, и порог
    # теперь общий на всех них. Именно поэтому оба числа переехали в Settings (L-2): считать 429
    # первые сутки после выката и поднимать `PUBLIC_ANALYTICS_IP_PER_WINDOW` по факту (A3-FR-06),
    # а не выбирать между «режем людей» и «релиз ради одной цифры».
    await enforce(
        redis,
        [
            Window(
                key=f"rl:pubanalytics:net:{ip_bucket(ip)}",
                limit=settings.public_analytics_ip_per_window,
                window_sec=settings.public_analytics_ip_window_sec,
            )
        ],
    )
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
    # D-183: с включённой привязкой `session_id` — `launch_ref` (HMAC запуска), а сам запуск в
    # props не кладётся. Тот же хэш лежит в колонке `launch_id` строк человека этого запуска —
    # намеренно (tester 12.10, №8): связанные и запоздавшие несвязанные строки одного запуска
    # воронка входа считает ОДНИМ запуском. Обе стороны — только pre-auth экраны входа; ни токена,
    # ни метки магазина в них нет, а из открытого запуска (props старых строк) ссылку без ключа
    # не посчитать (security 12.10, H-1).
    actor_on = analytics.actor_enabled()
    sid = analytics.preauth_session_id(body.launch_id)
    platform = body.platform if body.platform in ("android", "ios") else None
    accepted = 0
    code_written = False
    for ev in body.events:
        reason = _validate_public_event(ev)
        if reason is not None:
            # `launch_id` в лог не пишем: он и есть идентификатор эпизода. Печатаем тип и
            # причину - этого хватает, чтобы отличить старый клиент от заливки мусора.
            _log.warning("[analytics public] drop %s: %s", ev.type, reason)
            continue
        # Дедуп-ключ - ЗАЯВКА на событие, а не отметка «принято» (M-5). Раньше он ставился и
        # оставался лежать 48 часов, даже если событие тут же отбивала квота или ПД-гард: id
        # сгорал, и честный сетевой ретрай (единственный сценарий, ради которого дедуп и нужен)
        # уже не доезжал. Теперь при отказе ключ снимается (`redis.delete` в обеих ветках ниже).
        #
        # Порядок «заявка → квота», а не «квота → заявка», выбран сознательно: SET NX остаётся
        # единственной атомарной точкой, поэтому ретрай уже принятого батча отсекается ДО
        # квоты и не съедает бюджет запуска. Обратный порядок чинил бы M-5 без DEL, но вернул
        # бы старую проблему. Остаточная цена - падение процесса между заявкой и снятием: id
        # сгорает на 48ч, как раньше сгорал при каждом отказе.
        #
        # Неймспейс отдельный (A3-FR-08): публичный поток не должен иметь возможности влиять на
        # дедуп авторизованного даже теоретически.
        dedup_key = f"analytics:pubdedup:{ev.client_event_id}"
        fresh = await redis.set(dedup_key, "1", ex=_DEDUP_TTL, nx=True)
        if not fresh:
            continue
        # Суточная квота на ЗАПУСК — по ПРИНЯТЫМ событиям, не по запросам: иначе один launch_id
        # заливал бы по десять событий каждым запросом. Лишнее - тихий дроп, а не 429: отказом мы
        # бы научили клиент ретраить то, что и так избыточно (A3-FR-06).
        try:
            await enforce(
                redis,
                [
                    Window(
                        key=f"rl:pubanalytics:launch:{sid}",
                        limit=settings.public_analytics_launch_per_day,
                        window_sec=86_400,
                    )
                ],
            )
        except RateLimited:
            _log.warning("[analytics public] drop %s: launch_daily_cap", ev.type)
            await redis.delete(dedup_key)
            continue
        # props собираются ЗАНОВО из разрешённых ключей, а не копируются с фильтром: в
        # публичном канале «что не запрещено» и «что разрешено» обязаны быть одним списком.
        props: dict[str, Any] = {} if actor_on else {"launch_id": body.launch_id}
        screen = (ev.props or {}).get("screen")
        if screen is not None:
            props["screen"] = screen
        # Батч авторитетнее события (как в /analytics/batch), но платформа из props не
        # теряется, если клиент прислал её только там.
        event_platform = (ev.props or {}).get("platform")
        if platform or event_platform:
            props["platform"] = platform or event_platform
        try:
            analytics.emit(session, ev.type, session_id=sid, props=props or None)
        except ValueError:
            # ПД-гард отбил событие - строки не будет, значит и заявку на id надо снять
            # (M-5). Тут это скорее дисциплина, чем польза: отказ детерминирован (те же props
            # дадут его снова), но «ключ живёт ровно у принятых событий» должно быть правдой
            # без оговорок, иначе следующий читатель кода будет гадать.
            _log.warning("[analytics public] drop %s: pd_key_in_props", ev.type)
            await redis.delete(dedup_key)
            continue
        accepted += 1
        code_written = code_written or (
            ev.type == "client:screen_view" and props.get("screen") == "Code"
        )
    if accepted:
        # Общий бюджет списывается ровно на принятые события — отбитые allowlist'ом и дедупом
        # строк не создают, значит и бюджета не стоят. TTL с запасом на сутки: ключ дневной.
        pipe = redis.pipeline(transaction=False)
        pipe.incrby(global_key, accepted)
        pipe.expire(global_key, 2 * 86_400)
        await pipe.execute()
        await session.commit()
    if code_written:
        # Волна 2 (tester 12.10, LOW): «у запуска есть строка экрана Code» — только по ней
        # авторизованный батч ходит в базу за pre-auth строками (`_link_preauth`). После коммита:
        # отметка без строки стоила бы лишней выборки, строка без отметки — потерянной привязки.
        # Отметка ничего не связывает сама: связывает сервер, по строкам, после входа по коду.
        await redis.set(_code_mark_key(sid), "1", ex=_CODE_MARK_TTL)
    return Response(status_code=204)
