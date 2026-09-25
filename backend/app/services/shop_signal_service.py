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

import logging
import time

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import ShopInteractionOutcome, ShopPlacement
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_interaction import LANE_ADULT, LANE_KIDS_SHOP, ShopInteraction
from app.models.shop_product_features import ShopProductFeatures
from app.schemas.shop import ShopDecisionIn
from app.services import feed_log, shop_features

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
        )
    )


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
