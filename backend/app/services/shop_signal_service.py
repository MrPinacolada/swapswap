"""shop_signal_service — журнал решений по карточкам Shop (план ленты 25.09, S-LOG; аудит §7,
шаг 0). Близнец `feed_signal_service.record_swipe` для ленты магазинов.

Два приёмника:
- `record_decision` — строка `shop_interactions` на сердце / снятие сердца / скип / «в гардероб»,
  в транзакции самого действия (коммит — за роутером, как у Даром);
- `bump_out` — уход в магазин. В журнал он НЕ пишется (M-1/D-60: строка «человек + товар + точное
  время» рядом с `shop_out_clicks` восстанавливала бы связку subid → человек), а живому профилю
  отдаётся эфемерным счётчиком Valkey по (линия, атомик, магазин, семья цвета) без `product_id`,
  с TTL `shop_out_counter_ttl_sec`. Долгая память об уходе — только `shop_out_intents`.

Оба — ТОЛЬКО при `feed_signals_enabled` (D-127, тот же гард, что у `record_swipe`): выключен —
довесок принят и молча проигнорирован, ни строки, ни счётчика. Действие важнее телеметрии: всё,
что касается Valkey, best-effort.
"""

from __future__ import annotations

import logging

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import ShopInteractionOutcome, ShopPlacement
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_interaction import LANE_ADULT, LANE_KIDS_SHOP, ShopInteraction
from app.schemas.shop import ShopDecisionIn
from app.services import shop_color_map

_log = logging.getLogger(__name__)

# Идемпотентность ретраев HTTP-вызова — как у Даром (SET NX EX 48h), но своё пространство ключей:
# `interaction_id` клиенты генерируют независимо в двух лентах, и совпадение не должно гасить
# решение соседней ленты. Исход в ключе (ревью S-LOG): клиент может выдать один id на показ
# карточки, и тогда «сердце → снять сердце» на той же карточке — два решения, а не ретрай.
_DEDUP_TTL_SEC = 48 * 3600


def _dedup_key(user_id: int, outcome: ShopInteractionOutcome, interaction_id: str) -> str:
    return f"feed:shop:sig:dedup:{user_id}:{outcome.value}:{interaction_id}"


def out_counter_key(user_id: int) -> str:
    """Hash эфемерных уходов человека: поле `lane|category_key|store_id|color_family` → число."""
    return f"feed:shop:out:{user_id}"


def lane_of(product: ShopProduct, store: ShopStore) -> str:
    """Линия профиля по ТОВАРУ. Правило ветки то же, что у видимости в ленте
    (`shop_service._visible_where`): `attrs.branch`, по умолчанию — от размещения магазина."""
    branch = (product.attrs or {}).get("branch")
    if not isinstance(branch, str) or not branch:
        branch = "kids" if store.placement == ShopPlacement.KIDS else "women"
    return LANE_KIDS_SHOP if branch == "kids" else LANE_ADULT


def _color_family(product: ShopProduct) -> str | None:
    raw = (product.attrs or {}).get("color")
    return shop_color_map.color_family(raw) if isinstance(raw, str) else None


async def _load(
    session: AsyncSession, product_id: int
) -> tuple[ShopProduct, ShopStore, str | None] | None:
    row = (
        await session.execute(
            select(ShopProduct, ShopStore, Category.group_key)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .outerjoin(Category, Category.key == ShopProduct.category_key)
            .where(ShopProduct.id == product_id)
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1], row[2]


async def record_decision(
    session: AsyncSession,
    redis: Redis,
    *,
    user_id: int,
    product_id: int,
    outcome: ShopInteractionOutcome,
    body: ShopDecisionIn | None,
) -> None:
    """Одна строка `shop_interactions` на НАСТОЯЩЕЕ решение. Роутер зовёт её только на реальную
    смену состояния (вставка сердца, удаление сердца, новый скип, созданная вещь в шкафу) — повтор
    идемпотентной ручки строк не плодит; ретрай одного вызова с тем же `interaction_id` гасит
    дедуп. Вызывается ДО коммита роутера: строка едет тем же коммитом, что само действие."""
    if not get_settings().feed_signals_enabled:
        return  # D-127: сбор выключен — довесок принят и проигнорирован
    signals = body or ShopDecisionIn()
    if signals.interaction_id is not None:
        try:
            fresh = await redis.set(
                _dedup_key(user_id, outcome, signals.interaction_id),
                "1",
                ex=_DEDUP_TTL_SEC,
                nx=True,
            )
            if not fresh:
                return  # ретрай уже записанного вызова
        except Exception:  # noqa: BLE001 — Valkey лёг: пишем без дедупа, дубль дешевле потери
            _log.warning("shop-signals: dedup check failed, writing without dedup")
    loaded = await _load(session, product_id)
    if loaded is None:
        return  # карточку уже сняли из каталога — снимать нечего
    product, store, group_key = loaded
    photo_views = signals.photo_views
    if photo_views is not None:
        # §4.5 Даром: число пролистанных кадров не больше, чем их есть у карточки.
        photo_views = min(photo_views, len(product.pictures or []))
    session.add(
        ShopInteraction(
            user_id=user_id,
            product_id=product.id,
            store_id=product.store_id,
            outcome=outcome,
            lane=lane_of(product, store),
            category_key=product.category_key,
            group_key=group_key,
            color_family=_color_family(product),
            dwell_ms=signals.dwell_ms,
            photo_views=photo_views,
            zoomed=signals.zoomed,
            position=signals.position,
            session_seq=signals.session_seq,
            explore=signals.explore,
        )
    )


async def bump_out(session: AsyncSession, redis: Redis, *, user_id: int, product_id: int) -> None:
    """Уход в магазин → +1 эфемерному счётчику (линия, атомик, магазин, семья цвета) человека.
    Без `product_id` и без строки в базе (M-1/D-60). Best-effort и после всех коммитов ухода:
    счётчик не важнее ссылки в магазин."""
    s = get_settings()
    if not s.feed_signals_enabled:
        return
    try:
        loaded = await _load(session, product_id)
        if loaded is None:
            return
        product, store, _group = loaded
        field = "|".join(
            (
                lane_of(product, store),
                product.category_key or "",
                str(product.store_id),
                _color_family(product) or "",
            )
        )
        key = out_counter_key(user_id)
        pipe = redis.pipeline(transaction=True)
        pipe.hincrby(key, field, 1)
        pipe.expire(key, s.shop_out_counter_ttl_sec)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — сигнал не важнее ухода в магазин
        _log.warning("shop-signals: out counter bump failed (user %s)", user_id)
