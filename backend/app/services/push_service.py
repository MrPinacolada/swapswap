"""Фанаут пушей (D-30 / D-129). Дополняет WS-фанаут, не заменяет его.

ВСЯ ПОЛИТИКА ЖИВЁТ ЗДЕСЬ, и это не вкусовое решение:

* не в провайдере — он обязан остаться тупым транспортом, иначе FCM- и APNs-адаптеры разъедутся
  в политике, и одна из платформ однажды пробьёт ночь;
* не в вызывающих — точек фанаута два десятка, одна забытая = пуш в три часа ночи.

Порядок гардов (каждый со своим счётчиком, см. §5 плана):
    1. провайдер выключен            → push_send:disabled
    2. нет трансграничного согласия   → push_send:no_consent
    3. аккаунт удалён                → молча
    4. нет ни одного токена          → push_send:no_token
    5. тихие часы по МЕСТНОМУ времени → push_send:quiet_hours
    6. идемпотентность (SET NX)      → push_send:duplicate
    7. частотный потолок (только чат) → push_send:rate_limited
    8. отправка                      → push_send:sent / :provider_error / push_token:pruned

Согласие читается В МОМЕНТ ОТПРАВКИ, а не снимком при постановке задачи (прецедент D-122):
иначе пуш уедет после отзыва.

⚠️ КАКОЕ ИМЕННО СОГЛАСИЕ (owner 2026-08-31). Одно — `User.trans_border_consent`, то самое, что
берётся на экране согласий при регистрации. Отдельной галки на пуши больше НЕТ: владелец свёл
все трансграничные цели в одну («мне не нравится куча галок… на мой страх и риск»). Поле
`User.push_transborder_consent` осталось в БД мёртвым (см. модель) — читать его отсюда нельзя,
иначе у одной правды снова окажется два места хранения.

Доставка best-effort от начала до конца: ни одно исключение отсюда не выходит наружу, падение
пуша никогда не ломает запрос и не откатывает БД-переход.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.ratelimit import RateLimited, Window, enforce
from app.core.redis import redis
from app.models.device_token import DeviceToken
from app.models.user import User
from app.services import analytics, geo, presence, push_copy
from app.services.push import (
    NO_TRANSPORT,
    PushOutcome,
    PushPayload,
    PushProvider,
    make_push_provider,
)

_log = logging.getLogger("swap.push")

# ── Провайдеры: ПО ОДНОМУ НА ПЛАТФОРМУ, а не один на приложение ──────────────────────────────
# Кэш по ключу «режим:платформа», потому что тесты меняют режим на живом singleton'е настроек
# (см. memory: backend-test-settings-singleton) — иначе после переключения флага в тесте здесь
# навсегда остался бы провайдер, собранный на импорте.
_provider_cache: dict[str, PushProvider] = {}
# Единственный провайдер на весь процесс, подменяемый ТЕСТАМИ. В проде всегда None: там
# провайдер выбирается по платформе токена (`_provider_for`), а «нет транспорта» — это честная
# ошибка, а не рекордер, отчитывающийся «доставлено».
_test_provider: PushProvider | None = None


def set_test_provider(provider: PushProvider | None) -> None:
    """Тестовый шов. Без него тестам пришлось бы полагаться на то, что `live` без кред падает в
    провайдер, который врёт «отправлено», — а это ровно тот дефект, который здесь и чинится:
    зацементированная тестами полуконфигурация прода."""
    global _test_provider
    _test_provider = provider
    _provider_cache.clear()


def _provider_for(settings: Settings, platform: str) -> PushProvider:
    """Провайдер под платформу токена.

    Раньше любой noop (kill-switch ИЛИ неполные креды платформы) сводился к одному общему
    экземпляру, а тот возвращал `SENT`. В прод-конфигурации «FCM есть, APNs ещё нет» — то есть
    в первой же реальной — каждый iOS-пуш писал бы `push_send:sent`, не выйдя из процесса, и
    метрика, по которой решают «работают ли пуши», врала бы. Теперь ненастроенная платформа
    получает `NoTransportProvider` (см. `make_push_provider`)."""
    if _test_provider is not None:
        return _test_provider
    key = f"{settings.push_provider}:{platform}"
    cached = _provider_cache.get(key)
    if cached is None:
        cached = make_push_provider(settings, platform)
        _provider_cache[key] = cached
    return cached


def reset_providers() -> None:
    """Сброс кэша провайдеров — для тестов, которые переключают креды на живом singleton'е."""
    _provider_cache.clear()


async def aclose_providers() -> None:
    """Закрыть долгоживущие HTTP-клиенты провайдеров. Зовётся на shutdown API и воркера.

    До этого докстринг `egress.push_client()` обещал закрытие «на shutdown», а `aclose` не
    вызывался нигде — обещание было ложным (безвредно, но ровно так и накапливаются
    комментарии, которым перестают верить)."""
    for provider in list(_provider_cache.values()):
        client = getattr(provider, "_client", None)
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001 — shutdown никогда не падает из-за пуш-клиента
                _log.debug("push: provider client close failed", exc_info=True)
    _provider_cache.clear()


# ── Тихие часы ───────────────────────────────────────────────────────────────────────────────
# Час считается по поясу города получателя (`geo.city_tz`): у 31 популярного — зона IANA, у
# остальных городов РФ — сдвиг из справочника (20.10). Раньше здесь была своя карта на три
# города MVP, и у Новосибирска или Владивостока тихие часы шли по Москве — утренний пуш
# «Сегодня» (волна 1 SWAP 2.0, §5.7) приходил бы ночью. Без города — Москва.


def local_now(city: str | None, *, now: datetime | None = None) -> datetime:
    """Момент в местном времени получателя."""
    return (now or datetime.now(UTC)).astimezone(geo.city_tz(city))


def local_hour(city: str | None, *, now: datetime | None = None) -> int:
    return local_now(city, now=now).hour


def is_quiet(settings: Settings, city: str | None, *, now: datetime | None = None) -> bool:
    """Окно пересекает полночь, поэтому сравнение двустороннее, а не диапазонное."""
    if not settings.push_quiet_enabled:
        return False
    h = local_hour(city, now=now)
    start, end = settings.push_quiet_start_hour, settings.push_quiet_end_hour
    if start == end:
        return False
    if start < end:
        return start <= h < end
    return h >= start or h < end


def quiet_seconds_left(
    settings: Settings, city: str | None, *, now: datetime | None = None
) -> int:
    """Секунд до конца тихого окна для этого города; 0 — окно не активно.

    Нужно вызывающему, а не самой доставке: тихие часы ОТБРАСЫВАЮТ пуш (решение владельца,
    D-129 п.3), но одноразовые NX-гарды напоминаний живут снаружи, в `deal_service`, и сгорали
    вхолостую — предупреждение, попавшее в ночь, не приходило уже никогда. Зная, сколько ждать,
    воркер укорачивает срок жизни гарда до утра вместо семи суток."""
    if not is_quiet(settings, city, now=now):
        return 0
    moment = local_now(city, now=now)
    end = settings.push_quiet_end_hour
    target = moment.replace(hour=end, minute=0, second=0, microsecond=0)
    if target <= moment:
        target += timedelta(days=1)
    # +60 с, чтобы следующий пятиминутный прогон крона застал гард уже истёкшим, а не ровно на
    # границе.
    return int((target - moment).total_seconds()) + 60


# ── Аналитика ────────────────────────────────────────────────────────────────────────────────


class _Metrics:
    """Счётчики копятся в памяти и пишутся ОДНОЙ короткой транзакцией в конце.

    Две ловушки, обе уже стоили крови в этом коде: `analytics.emit` кладёт строку в транзакцию
    ВЫЗЫВАЮЩЕГО, а сессия фанаута read-only и не коммитит — без своей транзакции метрика просто
    не запишется. И `emit` БРОСАЕТ на запрещённом ключе props (подстроки `token`, `device`
    запрещены), поэтому ключей вроде `device_token` здесь быть не может ни при каких условиях.
    """

    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def add(self, event: str, **props: Any) -> None:
        self.rows.append((event, {k: v for k, v in props.items() if v is not None}))

    async def flush(self, sm: async_sessionmaker[AsyncSession]) -> None:
        if not self.rows:
            return
        try:
            async with sm() as session, session.begin():
                for event, props in self.rows:
                    analytics.emit(session, event, props=props or None)
        except Exception:  # noqa: BLE001 — падение метрики не должно ронять доставку
            _log.warning("push analytics flush failed", exc_info=True)


# ── Фанаут ───────────────────────────────────────────────────────────────────────────────────


def _payload(
    settings: Settings, event_type: str, entity_id: int, body: str | None = None
) -> PushPayload:
    if settings.push_copy_mode == "alert":
        copy = push_copy.copy_for(event_type)
        return PushPayload(
            event_type=event_type, entity_id=entity_id, title=copy.title, body=body or copy.body
        )
    return PushPayload(event_type=event_type, entity_id=entity_id)


# Срок жизни гарда «пуш в полёте». Ставится ДО отправки (иначе два параллельных фанаута по
# одному событию отправят дубль), продлевается до `push_dedup_ttl_sec` только по факту
# доставки. Две минуты — заведомо больше самой долгой попытки с ретраями и заведомо меньше
# пятиминутного шага крона, то есть первый же ретрай застанет ключ истёкшим.
_INFLIGHT_TTL_SEC = 120


async def _already_sent(key: str, ttl: int) -> bool:
    """True = такой пуш этому человеку уже уходил (или уходит прямо сейчас). Valkey недоступен →
    считаем, что не уходил: дубль уведомления неприятен, молчание — хуже."""
    try:
        return not await redis.set(key, "1", ex=ttl, nx=True)
    except Exception:  # noqa: BLE001
        _log.warning("push dedup unavailable (Valkey) — sending anyway")
        return False


async def _extend(key: str, ttl: int) -> None:
    """Доставлено — гард живёт полный срок идемпотентности."""
    try:
        await redis.set(key, "1", ex=ttl)
    except Exception:  # noqa: BLE001
        _log.debug("push dedup extend failed", exc_info=True)


async def _release(key: str) -> None:
    """Не доставлено — гард снимаем немедленно, чтобы ретрай не упёрся в нашу же неудачу."""
    try:
        await redis.delete(key)
    except Exception:  # noqa: BLE001
        _log.debug("push dedup release failed", exc_info=True)


async def _rate_limited(key: str, interval: int) -> bool:
    try:
        await enforce(redis, [Window(key, 1, interval)])
    except RateLimited:
        return True
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации доставки
        _log.warning("push rate-limit unavailable (Valkey)")
    return False


async def _prune(sm: async_sessionmaker[AsyncSession], token: str) -> None:
    """Мёртвый токен удаляем ПО ЗНАЧЕНИЮ: провайдер возвращает токен, а не user_id (именно ради
    этого в D-129 появился UNIQUE(token))."""
    try:
        async with sm() as session, session.begin():
            await session.execute(delete(DeviceToken).where(DeviceToken.token == token))
    except Exception:  # noqa: BLE001
        _log.warning("push: failed to prune dead token", exc_info=True)


@dataclass(frozen=True)
class NotifyResult:
    """Что случилось с фанаутом. Нужен вызывающим, у которых снаружи есть одноразовый гард
    (лестница напоминаний): без исхода они сжигали его вхолостую."""

    sent: int = 0
    quiet: int = 0
    errors: int = 0
    # Максимум по получателям, которых заглушили тихие часы: столько секунд ждать до утра.
    quiet_retry_after_sec: int = 0


async def notify(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_ids: Iterable[int],
    event_type: str,
    entity_id: int,
    dedup: str | None = None,
    rate_limit: bool = False,
    body: str | None = None,
    window_checked: bool = False,
    skip_active: bool = False,
) -> NotifyResult:
    """Отправить no-PD пуш перечисленным получателям. Никогда не бросает.

    `dedup` — дискриминатор идемпотентности СВЕРХ пары (event_type, entity_id). Нужен там, где
    одна сущность законно порождает несколько разных пушей: у напоминаний это timepoint, у чата
    — id сообщения. Без него повтор идемпотентного `POST /deals/{id}/confirm` слал бы дубль.

    `rate_limit` — частотный потолок 1/мин на (получателя, сущность). Включается ТОЛЬКО для
    чата: остальные события редки по своей природе, и лимитер на них только съедал бы Valkey.

    `body` — текст вместо типового из `push_copy` (05.10, владелец): единственный такой пуш —
    «подешевела» по сохранённому в Shop (`shop_saved_push`), где в тексте категория вещи и
    магазин. Остальные пуши его не передают и остаются типовыми. Владелец принял расхождение с
    п. 4.1а политики (legal 05.10).

    `window_checked` — вызывающий сам отправляет только в дневное окно по поясу города
    получателя (пуши по сохранённому в Shop: 9–11 местного), и тихие часы по Москве здесь не
    проверяются. Иначе для городов восточнее UTC+4 всё окно попадало в московскую ночь, и пуш не
    уходил никогда (tester 05.10, H-2).

    `skip_active` — не слать тем, кто сейчас в приложении (`presence`, волна 3: готовая примерка
    и так придёт в ленту следующей карточкой).
    """
    try:
        return await _notify(
            sm,
            user_ids=user_ids,
            event_type=event_type,
            entity_id=entity_id,
            dedup=dedup,
            rate_limit=rate_limit,
            body=body,
            window_checked=window_checked,
            skip_active=skip_active,
        )
    except Exception:  # noqa: BLE001 — пуш best-effort, запрос он не ломает никогда
        _log.warning("push fanout failed for %s", event_type, exc_info=True)
        return NotifyResult()


async def _send_to_token(
    settings: Settings,
    tok: DeviceToken,
    payload: PushPayload,
    *,
    event_type: str,
    metrics: _Metrics,
    dead: list[str],
) -> bool:
    """Одна отправка. Возвращает True на успешной доставке. Исключения не выпускает: транспорт
    одного получателя не имеет права уронить остальных."""
    provider = _provider_for(settings, tok.platform)
    try:
        result = await provider.send(token=tok.token, platform=tok.platform, payload=payload)
    except asyncio.CancelledError:
        raise  # бюджет фанаута истёк — это не ошибка провайдера, счётчик не портим
    except Exception:  # noqa: BLE001
        _log.warning("push send raised for platform %s", tok.platform, exc_info=True)
        metrics.add("push_send:provider_error", event_type=event_type, platform=tok.platform)
        return False
    if result.outcome is PushOutcome.SENT:
        metrics.add("push_send:sent", event_type=event_type, platform=tok.platform)
        return True
    if result.outcome is PushOutcome.INVALID_TOKEN:
        dead.append(tok.token)
        metrics.add("push_token:pruned", platform=tok.platform, reason=result.reason or "invalid")
        return False
    if result.reason == NO_TRANSPORT:
        # Отдельный счётчик, а не provider_error: это дефект КОНФИГУРАЦИИ (нет кред под эту
        # платформу), чинится он в переменных окружения, и смешивать его с сетевыми сбоями
        # провайдера — значит потерять единственный сигнал «половина парка не получает ничего».
        metrics.add("push_send:no_transport", event_type=event_type, platform=tok.platform)
        return False
    metrics.add(
        "push_send:provider_error",
        event_type=event_type,
        platform=tok.platform,
        status=result.status,
    )
    return False


async def _notify(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_ids: Iterable[int],
    event_type: str,
    entity_id: int,
    dedup: str | None,
    rate_limit: bool,
    body: str | None = None,
    window_checked: bool = False,
    skip_active: bool = False,
) -> NotifyResult:
    ids = list(dict.fromkeys(uid for uid in user_ids if uid))  # де-дуп, порядок сохраняем
    if ids and skip_active:
        here = await presence.active(redis, ids)
        ids = [uid for uid in ids if uid not in here]
    if not ids:
        return NotifyResult()
    settings = get_settings()
    metrics = _Metrics()

    if not settings.darom_enabled and push_copy.is_darom(event_type):
        # Волна 7 (2.2): один замок на все пути Даром-пушей — API, вердикты CRM, задачи модерации.
        # Флаг выключают в день закрытия Даром (волна 8); до него пуши живых сделок нужны.
        metrics.add("push_send:darom_off", event_type=event_type)
        await metrics.flush(sm)
        return NotifyResult()

    if settings.push_provider != "live":
        # Троттлим: этот счётчик пишется на КАЖДОЕ пуш-достойное событие, пока фича выключена
        # (сегодняшнее состояние прода), каждый раз своей транзакцией, а ретеншн серверные
        # analytics-строки не чистит вовсе. Часовой heartbeat говорит ровно то же самое.
        if not await _already_sent(f"push:metric:disabled:{event_type}", 3600):
            metrics.add("push_send:disabled", event_type=event_type)
            await metrics.flush(sm)
        return NotifyResult()

    if len(ids) > settings.push_max_recipients:
        # Городской фанаут `event:*` адресуется всем, кто видел анонс. Потолок здесь — не
        # оптимизация, а страховка от того, чтобы админский запрос не превратился в рассылку
        # на неопределённое число получателей внутри одного HTTP-вызова.
        metrics.add("push_send:recipients_capped", event_type=event_type, dropped=len(ids))
        ids = ids[: settings.push_max_recipients]

    payload = _payload(settings, event_type, entity_id, body)

    # Согласие + удаление + город + токены — двумя запросами в одной read-only сессии.
    async with sm() as session:
        rows = (
            await session.execute(
                select(User.id, User.city, User.trans_border_consent, User.deleted_at).where(
                    User.id.in_(ids)
                )
            )
        ).all()
        eligible: dict[int, str | None] = {}
        for uid, city, consent, deleted_at in rows:
            if deleted_at is not None:
                continue  # удалённый аккаунт — молча, без счётчика (§5.7 п.9)
            if not consent:
                metrics.add("push_send:no_consent", event_type=event_type)
                continue
            eligible[uid] = city
        tokens: list[DeviceToken] = []
        if eligible:
            tokens = list(
                await session.scalars(
                    select(DeviceToken).where(DeviceToken.user_id.in_(list(eligible)))
                )
            )

    by_user: dict[int, list[DeviceToken]] = {}
    for tok in tokens:
        by_user.setdefault(tok.user_id, []).append(tok)

    dead: list[str] = []
    quiet_users = 0
    quiet_retry = 0
    plan: list[tuple[str, list[DeviceToken]]] = []
    for uid, city in eligible.items():
        user_tokens = by_user.get(uid)
        if not user_tokens:
            metrics.add("push_send:no_token", event_type=event_type)
            continue
        # Тихие часы считаются ПОСЛЕ токенов ровно затем, чтобы у счётчика была платформа:
        # именно по нему в релизе 2 решается открытый вопрос D-129 п.3 (морозить окно ответа
        # или строить очередь отложенной доставки) — по данным, а не по мнениям. У человека без
        # устройства подавлять нечего, поэтому его считает `no_token`, а не `quiet_hours`.
        if not window_checked and is_quiet(settings, city):
            for tok in user_tokens:
                metrics.add("push_send:quiet_hours", event_type=event_type, platform=tok.platform)
            quiet_users += 1
            quiet_retry = max(quiet_retry, quiet_seconds_left(settings, city))
            continue
        key = f"push:sent:{event_type}:{entity_id}:{dedup or '-'}:{uid}"
        # Ключ ставится с КОРОТКИМ сроком «в полёте» и продлевается до суток только по факту
        # доставки. Прежняя редакция ставила сутки ДО отправки: один 503 от провайдера — и
        # ретрай воркера через пять минут упирался в дедуп, то есть событие глохло на сутки.
        if await _already_sent(key, _INFLIGHT_TTL_SEC):
            metrics.add("push_send:duplicate", event_type=event_type)
            continue
        if rate_limit and await _rate_limited(
            f"rl:push:{event_type}:{entity_id}:{uid}", settings.push_chat_min_interval_sec
        ):
            await _release(key)
            metrics.add("push_send:rate_limited", event_type=event_type)
            continue
        plan.append((key, user_tokens))

    sent = 0
    errors = 0
    if plan:
        sem = asyncio.Semaphore(settings.push_concurrency)

        async def _one_token(tok: DeviceToken) -> bool:
            async with sem:
                return await _send_to_token(
                    settings, tok, payload, event_type=event_type, metrics=metrics, dead=dead
                )

        async def _one_user(key: str, user_tokens: list[DeviceToken]) -> bool:
            outcomes = await asyncio.gather(*(_one_token(tok) for tok in user_tokens))
            ok = any(outcomes)
            # Судьба гарда решается ПО ЭТОМУ получателю, а не по всему фанауту: у одного
            # доехало, у другого 503 — второму обязан остаться шанс на ретрай.
            await (_extend(key, settings.push_dedup_ttl_sec) if ok else _release(key))
            return ok

        tasks = [asyncio.create_task(_one_user(key, toks)) for key, toks in plan]
        try:
            # Общий бюджет на СОБЫТИЕ, а не на токен: фанаут идёт внутри HTTP-запроса и внутри
            # пятиминутного крона, и без потолка один залипший провайдер держал бы и то, и другое.
            outcomes = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=settings.push_fanout_budget_sec,
            )
            sent = sum(1 for ok in outcomes if ok is True)
            errors = len(outcomes) - sent
        except TimeoutError:
            for task in tasks:
                task.cancel()
            # `.result()` может бросить (задача упала до отмены) — считаем аккуратно: подсчёт
            # исходов не имеет права превратиться во вторую аварию поверх первой.
            for task in tasks:
                if task.done() and not task.cancelled():
                    with contextlib.suppress(Exception):
                        sent += int(task.result() is True)
            errors = len(tasks) - sent
            # Гарды недоотправленных получателей не снимаем руками: у них короткий срок «в
            # полёте» (см. _INFLIGHT_TTL_SEC), и следующая попытка увидит их уже истёкшими.
            metrics.add("push_send:budget_exceeded", event_type=event_type)
            _log.warning("push fanout budget exceeded for %s (%d users)", event_type, len(tasks))

    for token in dead:
        await _prune(sm, token)
    await metrics.flush(sm)
    return NotifyResult(
        sent=sent, quiet=quiet_users, errors=errors, quiet_retry_after_sec=quiet_retry
    )
