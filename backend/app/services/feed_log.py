"""feed_log — серверный лог выдачи и маршрутизация холдаута (план ленты 25.09, Ф1; волна C).

Зачем. Каждое решение по карточке (свайп Даром, сердце/скип/шкаф Shop) пишется строкой журнала
(`item_interactions` / `shop_interactions`). Чтобы по журналу считать кривую обучения L(k),
несмещённую AUC на ε-карточках (IPS) и сравнивать плечи эксперимента, у строки должны быть: номер
страницы (`page_seq`), место в выдаче (`deck_position`), ε и его пропенсити, линия, плечо
(`variant`), формула, которая отдала страницу (`policy_version`), версия клиента и вариант
холодного старта. Всё это знает СЕРВЕР в момент отдачи страницы — клиент ничего не шлёт
(старые линии OTA получают лог бесплатно).

Как. Отдача страницы пишет в Valkey хэш `feed:log:meta:{uid}:{stream}`: служебные поля `_seq`
(счётчик страниц) и `_n` (сколько карточек отдано), плюс поле на карточку «id → страница|позиция|ε|
пропенсити|плечо|политика|холодный старт». Решение читает своё поле одним HGET. Первая страница
(полная перезагрузка) хэш сбрасывает: счёт страниц идёт от сборки колоды. Ключ живёт
`feed_log_meta_ttl_sec` от первой страницы; Valkey недоступен — лог просто пустой, лента и
решение не падают.

Срок и объём (гейт 25.09). Срок ключа ставится ОДИН раз — от первой страницы сессии (`EXPIRE NX`),
а не продлевается на каждой: иначе поле карточки со страницы 1 жило бы всю пагинацию и ещё
`feed_log_meta_ttl_sec` сверху, вразрез с опубликованным «в оперативном кэше не более 2 часов»
(потолок env — те же 2 ч). Полей карточек в хэше не больше `shop_feed_served_max`: за этим
порогом счётчики страниц и позиций идут дальше, а поля карточек не пишутся (Valkey общий с
брокером ARQ и в noeviction, расти на аккаунт он не должен).

Приватность. В хэше нет ничего, чего нет в строке журнала, и он живёт часы. В `analytics_events`
(псевдоним сессии, D-60) эти поля НЕ пишутся: высокоэнтропийных значений, общих для журнала с
user_id и аналитики с псевдонимом, быть не должно (урок волны A с dwell_ms). `page_seq` и
позиции — технические поля Цели 13: в журнале они NULL-яются через 14 дней.

Холдаут. Плечо — детерминированный hash(uid) по `feed_holdout_pct` (по умолчанию 0: маршрутизация
построена, эксперимент стартует в волне B). Служебные аккаунты (посевные, модераторы) — вне
эксперимента (`excl`), в Kids холдаута нет (switchback по сессиям).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.device_token import DeviceToken
from app.models.enums import TasteLane

_log = logging.getLogger(__name__)

SURFACE_DAROM: Final = "darom"
SURFACE_SHOP: Final = "shop"

VARIANT_HOLDOUT: Final = "v1"
VARIANT_TREATMENT: Final = "v2"
VARIANT_EXCLUDED: Final = "excl"

_SEQ = "_seq"
_N = "_n"
_PROP = "_prop"


def meta_key(user_id: int, stream: str) -> str:
    """Хэш меты отданных страниц одного потока выдачи человека. Поток — лента и режим:
    `darom` / `kids` у колоды Даром (`feed_deck.lane_of`), `shop_main` / `shop_kids` у Shop."""
    return f"feed:log:meta:{user_id}:{stream}"


def shop_stream(position: str) -> str:
    return f"shop_{position}"


#: Все потоки выдачи (удаление аккаунта сносит их разом). Имена колоды Даром — `feed_deck.LANE_*`
#: (здесь строками: `feed_deck` сам импортирует этот модуль).
ALL_STREAMS: Final = ("darom", "kids", shop_stream("main"), shop_stream("kids"))


# ── Холдаут ─────────────────────────────────────────────────────────────────────────────────


def holdout_bucket(user_id: int) -> int:
    """Детерминированная корзина 0..99. Своя соль — чтобы плечо не совпадало с другими
    экспериментами, которые тоже делят аккаунты по id."""
    digest = hashlib.sha256(f"feed-holdout:{user_id}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def variant_for(user_id: int, *, lane: TasteLane, service: bool, s: Settings) -> str:
    """Плечо эксперимента для линии. Холдаут (`v1`) получает политику v1 после исправлений Ф0
    (`feed_deck.deck_score_v1`), остальные — `v2` (живой профиль там, где он включён флагом).

    - Kids: холдаута нет (план §Kids п.10: switchback по сессиям), всегда `v2`;
    - служебные аккаунты (посевные, модераторы): `excl` — их решения в анализ не идут, а выдача у
      них та же, что у `v2`."""
    if lane is not TasteLane.ADULT:
        return VARIANT_TREATMENT
    if service:
        return VARIANT_EXCLUDED
    if s.feed_holdout_pct > 0 and holdout_bucket(user_id) < s.feed_holdout_pct:
        return VARIANT_HOLDOUT
    return VARIANT_TREATMENT


def uses_live_profile(surface: str, variant: str, s: Settings) -> bool:
    """Читает ли выдача этого плеча персональную часть живого профиля (режим `on` флага ленты и
    не холдаут). `shadow` профиль считает, но выдачу не меняет."""
    mode = s.feed_profile_v2 if surface == SURFACE_DAROM else s.shop_profile_v2
    return s.feed_signals_enabled and mode == "on" and variant != VARIANT_HOLDOUT


def policy_version(surface: str, *, live: bool, s: Settings, style: str | None = None) -> str:
    """Метка формулы, отдавшей страницу: лента, v1/v2 и ревизия весов (`feed_policy_rev`).

    `style` (волна 3; гейт tester 21.10, M-6) — слагаемое стиля в выдаче Shop: `st` — профиль или
    знак в обычной ленте, `sf` — «В твоём направлении», `sg` — «В духе знака». Без него реплей
    весов не отличил бы такие страницы от обычных."""
    tag = f"+{style}" if style else ""
    return f"{surface}-{'v2' if live else 'v1'}-{s.feed_policy_rev}{tag}"[:24]


# ── Запись отданной страницы ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ServedMeta:
    page_seq: int
    deck_position: int
    explore: bool | None
    explore_propensity: float | None
    variant: str | None
    policy_version: str | None
    cold_start_variant: str | None


def _pack(
    page_seq: int,
    pos: int,
    explore: bool | None,
    prop: float | None,
    variant: str,
    policy: str,
    cold: str | None,
) -> str:
    ex = "" if explore is None else ("1" if explore else "0")
    pr = "" if prop is None else f"{prop:.6f}"
    return "|".join((str(page_seq), str(pos), ex, pr, variant, policy, cold or ""))


def _unpack(raw: str) -> ServedMeta | None:
    parts = raw.split("|")
    if len(parts) != 7:
        return None
    try:
        return ServedMeta(
            page_seq=int(parts[0]),
            deck_position=int(parts[1]),
            explore=None if parts[2] == "" else parts[2] == "1",
            explore_propensity=float(parts[3]) if parts[3] else None,
            variant=parts[4] or None,
            policy_version=parts[5] or None,
            cold_start_variant=parts[6] or None,
        )
    except ValueError:
        return None


async def record_page(
    redis: Redis | None,
    s: Settings,
    *,
    user_id: int,
    stream: str,
    ids: Sequence[int],
    reset: bool,
    variant: str,
    policy: str,
    explore_ids: AbstractSet[int] | None = None,
    explore_propensity: float | None = None,
    cold_start_variant: str | None = None,
    explore_propensity_by_id: Mapping[int, float] | None = None,
    policy_by_id: Mapping[int, str] | None = None,
    position_start: int | None = None,
) -> int | None:
    """Записать мету отданной страницы. Возвращает её `page_seq` (None — Valkey недоступен).

    `reset` — первая страница (полная перезагрузка): счёт страниц и позиций идёт заново.
    `explore_ids` = None — лента не знает ε по карточке на отдаче (колода Даром: метку ставит
    свайп по ε-набору колоды), тогда поле ε пустое. `explore_propensity` = None на продолжении —
    берётся сохранённое при сборке (`_prop`). `explore_propensity_by_id` — своя пропенсити у
    подмешанной карточки (Shop выбирает ε равномерно по магазинам, и у товаров разных магазинов она
    разная); остальным — `explore_propensity`. `policy_by_id` — своя метка формулы у карточки
    («Похожие» Даром: `…+sim`). `position_start` — позиция первой карточки, когда страница не
    продолжает отданное, а заменяет буфер клиента (курсор решения, волна E): счёт позиций
    переставляется на неё, иначе выброшенный буфер раздувал бы позиции. Best-effort целиком."""
    if redis is None or not s.feed_signals_enabled:
        return None
    key = meta_key(user_id, stream)
    try:
        pipe = redis.pipeline(transaction=True)
        if reset:
            pipe.delete(key)
        pipe.hincrby(key, _SEQ, 1)
        if position_start is None:
            pipe.hincrby(key, _N, len(ids))
        else:
            pipe.hset(key, _N, str(position_start + len(ids)))
        # NX: срок — от первой страницы сессии, продления нет (см. шапку). В той же транзакции,
        # что создание ключа: сбой второй пачки не оставит хэш без срока.
        pipe.expire(key, s.feed_log_meta_ttl_sec, nx=True)
        pipe.hget(key, _PROP)
        res = await pipe.execute()
        page_seq, stored_prop = int(res[-4]), res[-1]
        served_n = int(res[-3]) if position_start is None else position_start + len(ids)
        prop = explore_propensity
        if prop is None and stored_prop:
            try:
                prop = float(stored_prop)
            except ValueError:
                prop = None
        start = served_n - len(ids)
        cap = s.shop_feed_served_max
        mapping: dict[str, str] = {
            str(iid): _pack(
                page_seq,
                start + idx,
                None if explore_ids is None else iid in explore_ids,
                (explore_propensity_by_id or {}).get(iid, prop),
                variant,
                (policy_by_id or {}).get(iid, policy),
                cold_start_variant,
            )
            for idx, iid in enumerate(ids)
            if start + idx < cap
        }
        if explore_propensity is not None:
            mapping[_PROP] = f"{explore_propensity:.6f}"
        if mapping:
            # EXPIRE NX и здесь: ключ мог исчезнуть между транзакциями (истёк срок посреди
            # листания, `forget` при удалении аккаунта) — тогда HSET создал бы его без срока.
            # NX не продлевает живой ключ, а пересозданному даёт свежий (повторный гейт 25.09).
            pipe2 = redis.pipeline(transaction=True)
            pipe2.hset(key, mapping=mapping)
            pipe2.expire(key, s.feed_log_meta_ttl_sec, nx=True)
            await pipe2.execute()
        return page_seq
    except Exception:  # noqa: BLE001 — лог выдачи не важнее страницы
        _log.warning("feed-log: page meta write failed (user %s)", user_id)
        return None


async def lookup(
    redis: Redis | None, *, user_id: int, stream: str, item_id: int
) -> ServedMeta | None:
    """Мета карточки из последних отданных страниц потока. Нет (карточка пришла не из ленты —
    поиск, сохранённые; мета истекла; Valkey лёг) → None, строка журнала пишется без лога."""
    if redis is None:
        return None
    try:
        raw = await redis.hget(meta_key(user_id, stream), str(item_id))  # type: ignore[misc]
    except Exception:  # noqa: BLE001 — телеметрия не важнее решения
        return None
    return _unpack(str(raw)) if raw else None


async def lookup_any(
    redis: Redis | None, *, user_id: int, streams: Sequence[str], item_id: int
) -> ServedMeta | None:
    """Первая найденная мета среди потоков (решение не знает, из какого режима отдана карточка)."""
    for stream in streams:
        meta = await lookup(redis, user_id=user_id, stream=stream, item_id=item_id)
        if meta is not None:
            return meta
    return None


async def lookup_many(
    redis: Redis | None, *, user_id: int, streams: Sequence[str], item_ids: Sequence[int]
) -> dict[int, ServedMeta]:
    """Мета пакета карточек (пакет просмотров): по одному HMGET на поток, первая найденная среди
    потоков. Нет меты — карточки нет в ответе (ε у такой строки пустое: метке клиента не верим,
    security 20.10 M-1)."""
    if redis is None or not item_ids:
        return {}
    ids = list(item_ids)
    try:
        pipe = redis.pipeline(transaction=False)
        for stream in streams:
            pipe.hmget(meta_key(user_id, stream), [str(i) for i in ids])
        per_stream = await pipe.execute()
    except Exception:  # noqa: BLE001 — телеметрия не важнее пакета
        return {}
    out: dict[int, ServedMeta] = {}
    for raws in per_stream:
        for iid, raw in zip(ids, raws, strict=True):
            if raw and iid not in out:
                meta = _unpack(str(raw))
                if meta is not None:
                    out[iid] = meta
    return out


async def client_version(session: AsyncSession, user_id: int) -> str | None:
    """Версия приложения — по последнему зарегистрированному устройству (регистрация пуш-токена
    её присылает). Клиент в запросах ленты версию не шлёт, а менять контракт ради лога нельзя
    (0.1.2 OTA не получает). Устройства нет — NULL."""
    return await session.scalar(
        select(DeviceToken.app_version)
        .where(DeviceToken.user_id == user_id, DeviceToken.app_version.is_not(None))
        .order_by(DeviceToken.updated_at.desc())
        .limit(1)
    )


async def forget(redis: Redis | None, user_id: int, streams: Sequence[str]) -> None:
    """Удаление аккаунта: мета отданных страниц уходит сразу, не по TTL. Best-effort."""
    if redis is None:
        return
    try:
        await redis.delete(*[meta_key(user_id, st) for st in streams])
    except Exception:  # noqa: BLE001
        _log.warning("feed-log: forget failed (user %s)", user_id)


__all__ = [
    "ALL_STREAMS",
    "SURFACE_DAROM",
    "SURFACE_SHOP",
    "VARIANT_EXCLUDED",
    "VARIANT_HOLDOUT",
    "VARIANT_TREATMENT",
    "ServedMeta",
    "client_version",
    "forget",
    "holdout_bucket",
    "lookup",
    "lookup_any",
    "lookup_many",
    "meta_key",
    "policy_version",
    "record_page",
    "shop_stream",
    "uses_live_profile",
    "variant_for",
]
