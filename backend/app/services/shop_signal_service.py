"""shop_signal_service — журнал решений по карточкам Shop (план ленты 25.09, S-LOG; аудит §7,
шаг 0). Близнец `feed_signal_service.record_swipe` для ленты магазинов.

Два приёмника:
- `record_decision` — строка `shop_interactions` на сердце / снятие сердца / скип / «в гардероб»,
  в транзакции самого действия (коммит — за роутером, как у Даром);
- `bump_out` — уход в магазин. В журнал он НЕ пишется (M-1/D-60: строка «человек + товар + точное
  время» рядом с `shop_out_clicks` восстанавливала бы связку subid → человек), а живому профилю
  отдаётся эфемерным счётчиком Valkey по (линия, атомик, магазин, семья цвета) без `product_id`,
  со сроком по сетке `shop_out_counter_ttl_sec` и только при `shop_out_counter_enabled` (читатель —
  живой профиль `feed_profile`; по умолчанию включён, описан в Цели 12). Долгая память об
  уходе — только `shop_out_intents`.

Оба — ТОЛЬКО при `feed_signals_enabled` (D-127, тот же гард, что у `record_swipe`): выключен —
довесок принят и молча проигнорирован, ни строки, ни счётчика. Действие важнее телеметрии: всё,
что касается Valkey, best-effort.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ShopInteractionOutcome, ShopPlacement
from app.models.new_accent import ShopView
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_interaction import LANE_ADULT, LANE_KIDS_SHOP, ShopInteraction
from app.models.shop_product_features import ShopProductFeatures
from app.schemas.shop import ShopDecisionIn, ShopViewIn
from app.services import analytics, feed_log, shop_features
from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.base import tokens

if TYPE_CHECKING:
    from app.services.shop_service import FeedFilters

_log = logging.getLogger(__name__)

# Идемпотентность (ревью S-LOG, 2-й проход): строку пишет только НАСТОЯЩАЯ смена состояния —
# вставка сердца, удаление сердца, новый скип, созданная вещь в шкафу; ретрай уже применённого
# вызова состояния не меняет, и роутер `record_decision` не зовёт. Поэтому своего дедупа по
# `interaction_id` (SET NX, как у Даром) здесь НЕТ, и это намеренно: ключ ставился ДО коммита
# роутера, и если транзакция откатывалась, ретрай того же вызова менял состояние по-настоящему,
# а строку терял — журнал расходился с `shop_favorites` / `shop_swipe_lefts`. Поле
# `interaction_id` клиент шлёт ради общего с Даром контракта (`SignalFieldsIn`).


def out_counter_key(user_id: int) -> str:
    """Hash эфемерных уходов человека: поле `lane|category_key|store_id|color_family` → число."""
    return f"feed:shop:out:{user_id}"


def out_counter_expires_at(now: float, ttl: int) -> int:
    """Конец счётчика: вторая граница сетки `ttl` после `now`, то есть через ttl..2·ttl. Любой уход
    внутри одного окна сетки ставит одно и то же значение — время ухода из срока не читается."""
    return (int(now) // ttl + 2) * ttl


#: Границы ценовых полос товара, ₽ (живой профиль, признак `price_band`, план ленты 25.09 Ф2):
#: полоса i — цена ниже i-й границы, последняя — дороже всех. Логарифмическая сетка: разница
#: 500 и 1000 ₽ для вкуса значит столько же, сколько 5 000 и 10 000.
PRICE_BAND_EDGES: tuple[int, ...] = (1000, 2000, 3500, 6000, 10_000, 20_000)

#: Какие жесты осмысленны у какого исхода (`04-feed-vertical-signals.md` §5).
_OUTCOME_GESTURES: dict[ShopInteractionOutcome, tuple[str, ...]] = {
    ShopInteractionOutcome.SKIP: ("scroll", "dismiss"),
    ShopInteractionOutcome.HEART: ("button", "double_tap"),
}
#: `photos_total` — SMALLINT; столько кадров у карточки не бывает, это потолок от мусора фида.
_PHOTOS_TOTAL_MAX = 100


def price_band(price: int | None) -> int | None:
    """Ценовая полоса товара (0…len(EDGES)). Цены нет — полосы нет."""
    if price is None or price <= 0:
        return None
    for i, edge in enumerate(PRICE_BAND_EDGES):
        if price < edge:
            return i
    return len(PRICE_BAND_EDGES)


def lane_of(product: ShopProduct, store: ShopStore) -> str:
    """Линия профиля по ТОВАРУ. Правило ветки то же, что у видимости в ленте
    (`shop_service._visible_where`): `attrs.branch`, по умолчанию — от размещения магазина."""
    branch = (product.attrs or {}).get("branch")
    if not isinstance(branch, str) or not branch:
        branch = "kids" if store.placement == ShopPlacement.KIDS else "women"
    return LANE_KIDS_SHOP if branch == "kids" else LANE_ADULT


def _color_family(product: ShopProduct, feats: ShopProductFeatures | None) -> str | None:
    """Снимок семьи цвета на момент решения (план ленты 25.09, Ф3): то же правило источников и
    ТОТ ЖЕ порог доверия, что у скора (`shop_features.trusted_color`). Читатель снимка (профиль)
    уверенности не видит — неуверенный ответ Sonnet учил бы цвет, которого в скоре нет (гейт
    tester волны D, находка 1)."""
    return shop_features.trusted_color(feats, product)


async def _load(
    session: AsyncSession, product_id: int
) -> tuple[ShopProduct, ShopStore, str | None, ShopProductFeatures | None] | None:
    row = (
        await session.execute(
            select(ShopProduct, ShopStore, Category.group_key, ShopProductFeatures)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .outerjoin(Category, Category.key == ShopProduct.category_key)
            .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .where(ShopProduct.id == product_id)
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1], row[2], row[3]


async def record_decision(
    session: AsyncSession,
    *,
    user_id: int,
    product_id: int,
    outcome: ShopInteractionOutcome,
    body: ShopDecisionIn | None,
    redis: Redis | None = None,
    filtered: bool | None = None,
    fixed: Sequence[str] | None = None,
) -> None:
    """Одна строка `shop_interactions` на НАСТОЯЩЕЕ решение. Роутер зовёт её только на реальную
    смену состояния (вставка сердца, удаление сердца, новый скип, созданная вещь в шкафу) — повтор
    идемпотентной ручки и ретрай уже применённого вызова строк не плодят. Вызывается ДО коммита
    роутера: строка едет тем же коммитом, что само действие, и откатывается вместе с ним."""
    if not get_settings().feed_signals_enabled:
        return  # D-127: сбор выключен — довесок принят и проигнорирован
    signals = body or ShopDecisionIn()
    loaded = await _load(session, product_id)
    if loaded is None:
        return  # карточку уже сняли из каталога — снимать нечего
    product, store, group_key, feats = loaded
    photo_views = signals.photo_views
    if photo_views is not None:
        # §4.5 Даром: число пролистанных кадров не больше, чем их есть у карточки.
        photo_views = min(photo_views, len(product.pictures or []))
    lane = lane_of(product, store)
    # Серверный лог выдачи (Ф1, волна C): мета отданной страницы Shop. Поток — позиция ленты,
    # из которой карточка отдана; решение из сохранённых или экрана магазина меты не имеет.
    meta = await feed_log.lookup_any(
        redis,
        user_id=user_id,
        streams=(feed_log.shop_stream("kids"), feed_log.shop_stream("main"))
        if lane == LANE_KIDS_SHOP
        else (feed_log.shop_stream("main"), feed_log.shop_stream("kids")),
        item_id=product.id,
    )
    # ε знает сервер (он подмешивал карточку); клиентская метка — только если меты нет.
    explore = meta.explore if meta is not None and meta.explore is not None else signals.explore
    # Жест осмыслен только у своего исхода: `scroll` / `dismiss` у скипа, `button` / `double_tap`
    # у сердца (04 §5). Скорость жеста — только у пролистывания: по ней оно и весит (5.1 п. 3).
    gesture = signals.gesture if signals.gesture in _OUTCOME_GESTURES.get(outcome, ()) else None
    session.add(
        ShopInteraction(
            user_id=user_id,
            product_id=product.id,
            store_id=product.store_id,
            outcome=outcome,
            lane=lane,
            category_key=product.category_key,
            group_key=group_key,
            color_family=_color_family(product, feats),
            price_band=price_band(product.price),
            filtered=filtered,
            scope_fixed=list(fixed) if fixed else None,
            dwell_ms=signals.dwell_ms,
            photo_views=photo_views,
            zoomed=signals.zoomed,
            info_opened=signals.info_opened,
            position=signals.position,
            session_seq=signals.session_seq,
            explore=explore,
            deck_position=meta.deck_position if meta else None,
            page_seq=meta.page_seq if meta else None,
            explore_propensity=meta.explore_propensity if meta and explore else None,
            variant=meta.variant if meta else None,
            policy_version=meta.policy_version if meta else None,
            cold_start_variant=meta.cold_start_variant if meta else None,
            client_version=await feed_log.client_version(session, user_id),
            ui=signals.ui,
            gesture=gesture,
            source=signals.source,
            view_ms_total=signals.view_ms_total,
            returns=signals.returns,
            exit=signals.exit,
            exit_v=signals.exit_v if gesture == "scroll" else None,
            reason_kind=signals.reason_kind,
            photos_total=min(len(product.pictures or []), _PHOTOS_TOTAL_MAX),
        )
    )


async def record_views(
    session: AsyncSession, redis: Redis | None, *, user_id: int, views: Sequence[ShopViewIn]
) -> int:
    """Строки `shop_views` пакетом (5.1 п. 6). Несуществующие товары молча отбрасываются (FK), а не
    роняют пакет: карточку могли снять из каталога между показом и отправкой. Гард флага сбора —
    у роутера.

    Security 20.10 (M-1, L-1): ε берётся из лога выдачи сервера, а не из пакета — по ε-показам
    считается общая для всех кривая усталости (COEC), и метка клиента позволяла одному аккаунту её
    переписать; повтор той же пары (товар, `session_seq`) внутри пакета — одна строка."""
    unique: dict[tuple[int, int | None], ShopViewIn] = {}
    for v in views:
        unique.setdefault((v.product_id, v.session_seq), v)
    ids = {pid for pid, _seq in unique}
    known = set(
        (await session.scalars(select(ShopProduct.id).where(ShopProduct.id.in_(ids)))).all()
    )
    served = await feed_log.lookup_many(
        redis,
        user_id=user_id,
        streams=(feed_log.shop_stream("main"), feed_log.shop_stream("kids")),
        item_ids=sorted(known),
    )
    rows = [
        ShopView(
            user_id=user_id,
            product_id=v.product_id,
            session_seq=v.session_seq,
            visible_ms=v.visible_ms,
            gesture=v.gesture,
            returns=v.returns,
            ui=v.ui,
            explore=served[v.product_id].explore if v.product_id in served else None,
            page=v.page,
            source=v.source,
            reason_kind=v.reason_kind,
            exit_v=v.exit_v,
        )
        for v in unique.values()
        if v.product_id in known
    ]
    session.add_all(rows)
    return len(rows)


#: Темы, которые могут косвенно раскрыть религию или здоровье (ст. 10 152-ФЗ, legal 02.10):
#: искать по ним можно, но ни в профиль, ни в агрегат спроса такие слова не идут. Префиксы
#: нормализованных токенов (`tokens()`).
SENSITIVE_PREFIXES: tuple[str, ...] = (
    "хиджаб",
    "никаб",
    "беремен",
    "кормящ",
    "ортопед",
    "послеоперац",
    "протез",
    "инвалид",
    "мусульман",
    "православ",
    "религиоз",
    "церков",
    "мечет",
    # Security 04.10 (M-2): список пропускал соседние формы и латиницу.
    "кормлен",
    "грудн",
    "hijab",
    "niqab",
    "хадж",
    "намаз",
    "абая",
    "абаи",
    "абаю",
    "паранд",
    "бандаж",
    "компрессион",
    "мастэктом",
    "онко",
    "диабет",
)
_DEMAND_MAX_WORDS = 3
_DEMAND_MAX_LEN = 24
_DEMAND_TTL_SEC = 90 * 86_400
#: Сколько слов спроса один человек может завести за сутки (security 04.10, M-2): ключи
#: `demand:{день}:{слово}` создавались без потолка, до тысяч в сутки с одного аккаунта.
_DEMAND_USER_WORDS_PER_DAY = 30
#: Повтор того же запроса в этом окне — листание и возвраты, а не новое намерение.
_SEARCH_DEDUP_WINDOW = timedelta(minutes=10)
#: Потолок строк `SEARCH` на человека в сутки (security 04.10, H-2): каждая первая страница под
#: запросом писала строку без дедупа, а живая свёртка читает их все на каждой странице ленты.
#: Константа в коде, не настройка окружения (владелец 04.10: без новых env).
SEARCH_ROWS_PER_DAY = 60


def demand_words(text: str | None) -> list[str]:
    """Слова запроса для агрегата спроса: только буквенные токены (`tokens()` = `[a-zа-я0-9]+`,
    цифры и латиница длиннее меток отброшены), не длиннее 24 символов, не больше трёх, без
    чувствительных тем. Построчно нигде не хранятся: только в суточном HyperLogLog по сессиям
    (`bump_demand_words`), откуда витрина спроса читает их с порогом по числу людей."""
    if not text:
        return []
    out: list[str] = []
    for tok in tokens(text):
        if tok.isdigit() or len(tok) > _DEMAND_MAX_LEN or len(tok) < 3:
            continue
        if any(tok.startswith(p) for p in SENSITIVE_PREFIXES):
            continue
        if re.fullmatch(r"[a-z0-9]{8,}", tok):
            continue  # латинские хвосты (ники, артикулы) словами спроса не считаем
        if tok not in out:
            out.append(tok)
        if len(out) >= _DEMAND_MAX_WORDS:
            break
    return out


def demand_key(day: str, word: str) -> str:
    return f"demand:{day}:{word}"


def demand_member(s: Settings, *, user_id: int, day: str) -> str:
    """Кто искал слово, для HyperLogLog: суточный псевдоним ЧЕЛОВЕКА, а не сессии (security
    04.10, M-2). Сессия меняется с токеном каждые полчаса, и порог «от 10» один человек набирал
    сам; к тому же псевдоним сессии совпадал с `session_id` событий аналитики и проверялся на
    членство. HMAC на секрете с днём в сообщении: сутки спустя тот же человек даёт другой
    псевдоним, обратно к `user_id` он не разворачивается."""
    mac = hmac.new(s.jwt_secret.encode(), f"demand:{day}:{user_id}".encode(), hashlib.sha256)
    return mac.hexdigest()[:16]


async def bump_demand_words(
    redis: Redis | None,
    s: Settings,
    *,
    user_id: int,
    words: Sequence[str],
    now: datetime,
) -> None:
    """Агрегат спроса (legal 02.10 п. 3): слово → HyperLogLog суточных псевдонимов людей,
    90 дней. Ни user_id, ни строки запроса; витрина показывает слово только от 10 разных людей.
    У человека суточная квота новых слов. Best-effort, только при `feed_signals_enabled`."""
    if redis is None or not words or not s.feed_signals_enabled:
        return
    day = now.date().isoformat()
    member = demand_member(s, user_id=user_id, day=day)
    quota_key = f"demand:u:{day}:{member}"
    try:
        # Счётчик и срок жизни одной транзакцией: упавший между ними клиент оставил бы вечный ключ.
        quota = redis.pipeline(transaction=True)
        quota.incrby(quota_key, len(words))
        quota.expire(quota_key, 2 * 86_400)
        used = int((await quota.execute())[0])
        if used > _DEMAND_USER_WORDS_PER_DAY:
            return
        pipe = redis.pipeline(transaction=True)
        for w in words:
            key = demand_key(day, w)
            pipe.pfadd(key, member)
            pipe.expire(key, _DEMAND_TTL_SEC)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — агрегат не важнее страницы
        _log.warning("shop-signals: demand words bump failed")


async def record_search(
    session: AsyncSession,
    *,
    user_id: int,
    position: str,
    filters: FeedFilters,
) -> None:
    """Строка `SEARCH` в журнале решений (поиск 02.10, 04-architecture.md §6): запрос как
    положительное решение без товара. Живая свёртка и ночной пересчёт читают её тем же
    `pair_decision`, что сердце (вес `W_SEARCH`, `p = e = w`). Категория и семья цвета пишутся,
    только когда запрос назвал их однозначно (одна категория, один цвет): запрос по целой группе
    из шторки это не «хочу джинсы». Зовёт первая страница ленты с поисковым скоупом, в той же
    транзакции (коммит за роутером), только при `feed_signals_enabled`.

    Security 04.10 (H-2): размеры в строку не пишутся (профиль их не читает, а список без
    потолка раздувал строку), повтор того же запроса в пределах десяти минут строки не даёт, и
    у человека суточный потолок строк (`SEARCH_ROWS_PER_DAY`): живая свёртка читает их все
    на каждой странице ленты. Время строки — до минуты (M-1): вместе с отдельной транзакцией
    это убирает точное совпадение с событиями аналитики той же загрузки."""
    s = get_settings()
    if not s.feed_signals_enabled:
        return
    cat = filters.categories[0] if len(filters.categories) == 1 else None
    group: str | None = None
    if filters.categories:
        groups = {ATOMIC_TO_GROUP.get(c) for c in filters.categories}
        if len(groups) == 1:
            group = groups.pop()
    axes: dict[str, Any] = {
        axis: list(vals)
        for axis, vals in (
            ("print", filters.print),
            ("fit", filters.fit),
            ("silhouette", filters.silhouette),
            ("length", filters.length),
        )
        if vals
    }
    color = filters.colors[0] if len(filters.colors) == 1 else None
    band = price_band(filters.price_max) if filters.price_max else None
    lane = LANE_KIDS_SHOP if position == "kids" else LANE_ADULT
    now = datetime.now(UTC)
    recent = (
        await session.execute(
            select(
                ShopInteraction.lane,
                ShopInteraction.category_key,
                ShopInteraction.group_key,
                ShopInteraction.color_family,
                ShopInteraction.price_band,
                ShopInteraction.search_axes,
                ShopInteraction.created_at,
            )
            .where(
                ShopInteraction.user_id == user_id,
                ShopInteraction.outcome == ShopInteractionOutcome.SEARCH,
                ShopInteraction.created_at >= now - timedelta(days=1),
            )
            .order_by(ShopInteraction.created_at.desc())
            .limit(SEARCH_ROWS_PER_DAY)
        )
    ).all()
    if len(recent) >= SEARCH_ROWS_PER_DAY:
        return
    if recent:
        last = recent[0]
        last_axes = dict(last.search_axes or {})
        same = (last.lane, last.category_key, last.group_key, last.color_family, last.price_band)
        if (
            same == (lane, cat, group, color, band)
            and last_axes == axes
            and last.created_at >= now - _SEARCH_DEDUP_WINDOW
        ):
            return
    # Текста запроса в журнале нет (legal 02.10): под `user_id` живут только разобранные оси. И
    # числа найденного нет (security 04.10, раунд 2): то же число лежит в событии `shop_search`
    # с псевдонимом сессии, и пара «минута + число» снова сводила человека с сессией. Профиль
    # его не читал.
    session.add(
        ShopInteraction(
            user_id=user_id,
            product_id=None,
            store_id=None,
            outcome=ShopInteractionOutcome.SEARCH,
            lane=lane,
            category_key=cat,
            group_key=group,
            color_family=color,
            price_band=band,
            search_axes=axes or None,
            client_version=await feed_log.client_version(session, user_id),
            created_at=now.replace(second=0, microsecond=0),
        )
    )


# ── Контекст ухода в магазин: почасовые счётчики (security 05.10, M-1) ─────────────────────────

#: Ключ счётчиков контекста за час, `outctx:{начало часа, unix}`. Поле — `entry|w|t`.
OUT_CONTEXT_PREFIX = "outctx:"
#: Ключ, который крон забрал в работу (RENAME атомарен: поздний инкремент того же часа ляжет
#: в новый ключ и уедет следующим прогоном, а не потеряется).
OUT_CONTEXT_FLUSHING = "outctx-flushing:"
#: Сколько живёт несброшенный час, если воркер лежит: потом счётчик теряется, а не копится.
OUT_CONTEXT_KEEP_SEC = 3 * 86_400


def out_context_hour(ts: float) -> int:
    return int(ts // 3600 * 3600)


async def bump_out_context(
    redis: Redis, *, entry: str | None, in_wardrobe: bool, after_tryon: bool
) -> None:
    """Уход в магазин → +1 к почасовому счётчику «откуда нажата кнопка × был ли товар в шкафу ×
    примеряла ли». Ни человека, ни сессии, ни товара, ни времени точнее часа: строки на уход
    нет вовсе, в базу попадает только агрегат за прошедший час (`flush_out_context`).

    Почему не событие на уход (так было первым заходом 05.10): у `analytics_events.id` сквозная
    последовательность, и событие контекста, записанное сразу за кликом, склеивалось с ним по
    соседнему id, а клик несёт сессию и товар (security 05.10, M-1, перепроверка).

    Срок ключа — граница по сетке часа (EXPIREAT), одинаковая для всех уходов часа: продление на
    каждом уходе отдавало бы время ухода через TTL. Best-effort: счётчик не важнее ссылки."""
    try:
        hour = out_context_hour(time.time())
        field = f"{entry or ''}|{int(in_wardrobe)}|{int(after_tryon)}"
        key = f"{OUT_CONTEXT_PREFIX}{hour}"
        pipe = redis.pipeline(transaction=True)
        pipe.hincrby(key, field, 1)
        pipe.expireat(key, hour + OUT_CONTEXT_KEEP_SEC)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — Valkey-хиккап не роняет уход в магазин
        _log.warning("shop out context counter skipped: Valkey unavailable")


async def flush_out_context(
    session: AsyncSession, redis: Redis, *, now: float
) -> tuple[int, list[str]]:
    """Прошедшие часы счётчиков → строки `shop_out_context` (по одной на сочетание признаков за
    час). Текущий час не трогаем: он ещё копится. Caller commits; ключ удаляется после
    успешного коммита вызывающим (`drop_out_context_keys`), чтобы падение базы не стёрло часы.

    Возвращает (сколько строк записано, какие ключи забраны): удалять вызывающий обязан ровно
    эти ключи, а не все `outctx-flushing:*` (security 05.10, LOW). Час, строки которого уже есть
    в базе (Valkey моргнул между коммитом и удалением), второй раз не пишется."""
    current = out_context_hour(now)
    written = 0
    taken: list[str] = []
    async for raw in redis.scan_iter(match=f"{OUT_CONTEXT_PREFIX}*", count=200):
        key = raw.decode() if isinstance(raw, bytes) else str(raw)
        try:
            hour = int(key.removeprefix(OUT_CONTEXT_PREFIX))
        except ValueError:
            continue
        if hour >= current:
            continue
        flushing = f"{OUT_CONTEXT_FLUSHING}{hour}"
        if await redis.exists(flushing):
            # Прошлый прогон забрал, но не дописал: сначала доливаем новый хвост туда же.
            tail: dict[Any, Any] = await redis.hgetall(key)  # type: ignore[misc]
            for field, value in tail.items():
                await redis.hincrby(flushing, field, int(value))  # type: ignore[misc]
            await redis.delete(key)
        else:
            await redis.rename(key, flushing)
    async for raw in redis.scan_iter(match=f"{OUT_CONTEXT_FLUSHING}*", count=200):
        key = raw.decode() if isinstance(raw, bytes) else str(raw)
        try:
            hour = int(key.removeprefix(OUT_CONTEXT_FLUSHING))
        except ValueError:
            continue
        taken.append(key)
        hour_iso = datetime.fromtimestamp(hour, UTC).isoformat()
        already = await session.scalar(
            select(AnalyticsEvent.id)
            .where(
                AnalyticsEvent.event_type == "shop_out_context",
                AnalyticsEvent.props["hour"].astext == hour_iso,
            )
            .limit(1)
        )
        if already is not None:
            continue
        counts: dict[Any, Any] = await redis.hgetall(key)  # type: ignore[misc]
        for field, value in counts.items():
            f = field.decode() if isinstance(field, bytes) else str(field)
            entry, w, t = (f.split("|") + ["", "0", "0"])[:3]
            analytics.emit(
                session,
                "shop_out_context",
                props={
                    "hour": hour_iso,
                    "entry": entry,
                    "in_wardrobe": w == "1",
                    "after_tryon": t == "1",
                    "count": int(value),
                },
            )
            written += 1
    return written, taken


async def drop_out_context_keys(redis: Redis, keys: Sequence[str]) -> None:
    """После коммита `flush_out_context`: удаляются ровно забранные этим прогоном часы."""
    if keys:
        await redis.delete(*keys)


async def bump_out(session: AsyncSession, redis: Redis, *, user_id: int, product_id: int) -> None:
    """Уход в магазин → +1 эфемерному счётчику (линия, атомик, магазин, семья цвета) человека.
    Без `product_id` и без строки в базе (M-1/D-60). Best-effort и после всех коммитов ухода:
    счётчик не важнее ссылки в магазин.

    Гейт 25.09: пишется только при `shop_out_counter_enabled` (читает живой профиль,
    `feed_profile.live_profile`; по умолчанию включён — legal-гейт 25.09, счётчик в Цели 12).
    Срок жизни — граница окна по сетке эпохи (EXPIREAT), а не TTL от последнего
    ухода: продление на каждом уходе отдавало время ухода до миллисекунды (PTTL, AOF)."""
    s = get_settings()
    if not (s.feed_signals_enabled and s.shop_out_counter_enabled):
        return
    try:
        loaded = await _load(session, product_id)
        if loaded is None:
            return
        product, store, _group, feats = loaded
        field = "|".join(
            (
                lane_of(product, store),
                product.category_key or "",
                str(product.store_id),
                _color_family(product, feats) or "",
            )
        )
        key = out_counter_key(user_id)
        pipe = redis.pipeline(transaction=True)
        pipe.hincrby(key, field, 1)
        ttl = s.shop_out_counter_ttl_sec
        pipe.expireat(key, out_counter_expires_at(time.time(), ttl))
        await pipe.execute()
    except Exception:  # noqa: BLE001 — сигнал не важнее ухода в магазин
        _log.warning("shop-signals: out counter bump failed (user %s)", user_id)
