"""ARQ-джобы поведенческих сигналов ленты (docs/architecture/feed-signals.md).

Три задачи:
- `flush_signal_aggregates` (5 мин) — слить Valkey-буферы трубы A (dwell/zoom) в колонки Item
  (RENAME-swap, паттерн `flush_impressions`);
- `recompute_taste_profiles` (03:20 — свой слот: heal-крон идёт в 03:15, retention в 03:00) —
  полный пересчёт агрегата вкуса из сырья за 90 дней (§3.2) + лесенка глубоких исходов (§12.3),
  затем ВТОРЫМ ШАГОМ ретеншн сырья (§3.3: purge внутри того же джоба, не отдельным cron-слотом —
  наследование слота retention.py поставило бы purge ДО агрегации и снесло сырьё раньше
  пересчёта);
- `recompute_coec_baseline` (еженедельно) — baseline favorite-rate по бакетам session_seq
  (§12.1, позиционная коррекция COEC, не ML).

Ретеншн — батчами по образцу `purge_chats` (`.limit()` В ЦИКЛЕ): §12.1 прямо предупреждает, что
`cleanup_swipe_lefts` (одиночный DELETE) образцом для этих объёмов НЕ годится — это будущая
крупнейшая таблица проекта.

Мастер-флаг `feed_signals_enabled` (§6) держит ОБЕ половины петли: запись сырья — в
`feed_signal_service`, ночной пересчёт профиля — в `recompute_taste_profiles` (см. его докстринг:
до 2026-08-30 гейта здесь не было, и профиль строился всем даже при выключенном сборе).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import Select, delete, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, InteractionOutcome, TasteSeason, WardrobeSourceType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.shop import ShopFavorite, ShopProduct, ShopSwipeLeft
from app.models.shop_out_intent import ShopOutIntent, product_token
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_item import WardrobeItem
from app.services import feed_signal_service

_log = logging.getLogger(__name__)

# Предохранитель батч-циклов: 4000 × retention_batch_size(500) = 2 млн строк за прогон — с
# запасом больше суточного прироста даже @10k DAU (§12.1); хвост доберёт завтрашний прогон.
_MAX_BATCHES = 4000

# §12.1: недельный COEC-baseline живёт в Valkey (крошечный: 3 бакета), потребители фазы 3/4
# читают его для norm_rate(вещь) = факт / ожидание-по-бакету.
COEC_BASELINE_KEY = "feed:coec:baseline"
_COEC_BUCKETS: list[tuple[str, int, int | None]] = [
    ("1_10", 0, 10),
    ("11_30", 11, 30),
    ("31_plus", 31, None),
]

# §12.3: веса лесенки. Глубочайшая стадия на пару (user, item), не сумма; негативный исход
# сторнирует позитив своей цепочки (вердикт пары = вес её стадии, не разность).
_W_FAVORITE = 1.0
_W_REQUESTED = 3.0
_W_COMPLETED = 6.0
_W_WARDROBE = 8.0  # надбавка мала намеренно: редкому сигналу большой вес дал бы rich-get-richer
_W_CANCELLED = -2.0  # ТОЛЬКО cancelled_by = receiver — отмена дарителем вкус не характеризует
_W_DISPUTED = -1.0  # спор — про экземпляр/дарителя, не про категорию: она платье ХОТЕЛА

# Лесенка ЛЕНТЫ МАГАЗИНОВ (21-feed-personalisation §4, владелец 22.09: «вкус ОДИН общий на обе
# ленты, действия в магазинах с меньшим весом»). Вкус тут один и тот же профиль
# `user_category_taste` — разные только веса, и они намеренно ниже, чем у Даром:
# - сердце на товаре +1, как и favorite в Даром: это тот же жест с той же ценой (бесплатная
#   закладка), и занижать его нечестно;
# - скип −0.5 против −2 у отмены в Даром: в магазине отказ чаще про ЦЕНУ, а не про категорию;
# - товар в гардеробе +2 (D-0.47): примерка «как впишется» — сильный интерес, но вещи у человека
#   нет, и ставить её вровень с завершённой сделкой (+6) значило бы врать про поведение;
# - уход в магазин +4 (фаза B, D-0.49, построена 23.09): самая глубокая стадия из доступных
#   ленте магазинов — шаг к покупке, но не покупка (подтверждения от партнёра нет), поэтому ниже
#   завершённой сделки Даром. Читается из `shop_out_intents` (там `user_id`), а НЕ из
#   `shop_out_clicks`: в журнале уходов только хэш сессии (D-60), и связывать его с человеком
#   нельзя — до фазы B именно поэтому уход и не учитывался.
# Те же четыре веса, суммой по `store_id`, дают вкус по магазину (`user_store_taste`).
_W_SHOP_FAVORITE = 1.0
_W_SHOP_SKIP = -0.5
_W_SHOP_WARDROBE = 2.0
_W_SHOP_OUT = 4.0
_DECAY_HALFLIFE_DAYS = 30.0  # затухание 2^(−age_days/30); сырьё 90д ⇒ хвост весит 0.125·w


def _season_of(ts: datetime) -> TasteSeason:
    """Сезон среза — от времени события (§3.2). Само правило на `TasteSeason.of`: его читает и
    лента Shop, когда выбирает, какой срез вкуса брать."""
    return TasteSeason.of(ts)


def _decay(now: datetime, ts: datetime) -> float:
    age_days = max((now - ts).total_seconds() / 86_400.0, 0.0)
    return float(2.0 ** (-age_days / _DECAY_HALFLIFE_DAYS))


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts


# ── Труба A: flush Valkey-буферов в Item ────────────────────────────────────────────────────


async def _drain_float_hash(
    session: AsyncSession, r: Redis, pending: str, flushing: str
) -> dict[int, float]:
    """RENAME-swap (контракт flush_impressions): новые инкременты копятся в свежем pending, пока
    сливаем; краш посреди — теряем минуты сигнала, не деньги. Значения float (демпфер §4.5)."""
    if not await r.exists(pending):
        return {}
    await r.rename(pending, flushing)
    raw: dict[str, str] = await r.hgetall(flushing)  # type: ignore[misc]
    await r.delete(flushing)
    return {int(k): float(v) for k, v in raw.items()}


def _half_up(v: float) -> int:
    """Ревью 2026-08-28: банкирский round() (0.5 → 0) съедал демпфированные вклады §4.5 —
    типичное накопленное за 5-мин окно значение у молодого аккаунта РОВНО 0.5 (один zoom или
    dwell-замер × feed_favorite_young_damp), и счётчик инкрементился на ноль при нормально
    прибавляющемся dwell_ms_sum. floor(x + 0.5): значения неотрицательны по построению
    (HINCRBYFLOAT только с damp ≥ 0)."""
    return int(v + 0.5)


async def flush_signals(session: AsyncSession, r: Redis) -> dict[str, int]:
    """dwell_ms_sum / dwell_samples / zoom_count из Valkey → Item (§3 труба A). Caller commits."""
    dwell = await _drain_float_hash(
        session, r, feed_signal_service.DWELL_SUM_PENDING, feed_signal_service.DWELL_SUM_FLUSHING
    )
    samples = await _drain_float_hash(
        session, r, feed_signal_service.DWELL_N_PENDING, feed_signal_service.DWELL_N_FLUSHING
    )
    zoom = await _drain_float_hash(
        session, r, feed_signal_service.ZOOM_PENDING, feed_signal_service.ZOOM_FLUSHING
    )
    for item_id, v in dwell.items():
        await session.execute(
            update(Item)
            .where(Item.id == item_id)
            .values(dwell_ms_sum=Item.dwell_ms_sum + _half_up(v))
        )
    for item_id, v in samples.items():
        await session.execute(
            update(Item)
            .where(Item.id == item_id)
            .values(dwell_samples=Item.dwell_samples + _half_up(v))
        )
    for item_id, v in zoom.items():
        await session.execute(
            update(Item).where(Item.id == item_id).values(zoom_count=Item.zoom_count + _half_up(v))
        )
    return {"dwell_flushed": len(dwell), "zoom_flushed": len(zoom)}


async def flush_signal_aggregates(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Крон 5 мин (ctx unused): слить Valkey-буферы трубы A в колонки Item."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        return await flush_signals(session, redis)


# ── Агрегат вкуса (§3.2) + лесенка (§12.3) ──────────────────────────────────────────────────


def _opted_users_subq() -> Select[tuple[int]]:
    """Охват пересчёта: ЖИВЫЕ аккаунты. Единая точка — все четыре источника ниже фильтруются ею.

    D-127 (owner 2026-08-28): основание договорное — профиль вкуса строится ВСЕМ, прежний
    opt-in Цели 11 снят. Из «всех» вычтены только удалившиеся.

    ⚠️ Прежняя редакция возвращала голый `select(User.id)` и обосновывала это тем, что «удаление
    аккаунта чистит и так, CASCADE». Это было НЕВЕРНО и стоило нам бессрочного профиля ушедших
    (гейт-прогон 2026-08-30): удаление у нас МЯГКОЕ — `account_service.delete_account` ставит
    `deleted_at`, строка `users` остаётся жить, поэтому `ondelete="CASCADE"` на
    `item_interactions.user_id` / `user_category_taste.user_id` не срабатывает НИКОГДА. Профиль
    удалившегося не только переживал удаление, но и обновлялся каждую ночь этим самым кроном.

    Отсюда же следует вторая половина фикса: `recompute_taste` первым шагом сносит агрегат всех,
    кого здесь нет, — значит после этой правки ночной прогон сам вычищает вкус ушедших. Сырьё и
    закладки подбирает `retention.purge_deleted_user_signals` (grace как у псевдонимизации).
    """
    return select(User.id).where(User.deleted_at.is_(None))


def _shop_scope_subq() -> Select[tuple[int]]:
    """Охват лесенок МАГАЗИНОВ. Сегодня совпадает с `_opted_users_subq` (живые аккаунты):
    выключатель «не подстраивать магазины» владелец снял 23.09 («всегда включено», D-0.49), и
    единственный способ выпасть из охвата — удалить аккаунт. Отдельное имя оставлено: охват
    магазинных лесенок — своя точка, и если он снова разойдётся с Даром (D-127), менять его
    надо здесь, а не в четырёх запросах."""
    return _opted_users_subq()


async def _rebuild_store_taste(
    session: AsyncSession, shop_pairs: dict[tuple[int, int | str], dict[str, Any]], at: datetime
) -> int:
    """Вкус по магазину (`user_store_taste`, фаза B): те же пары лесенки магазинов, Σ weight ×
    затухание по `(user, store)`. Возвращает число записанных строк.

    Таблица перестраивается ЦЕЛИКОМ (DELETE всех строк + INSERT), а не «снос вне охвата +
    upsert», как у `user_category_taste`. Разница по существу: у категорий срезы по сезону ВНЕ
    окна должны пережить пересчёт (сезонная память, §3.2), поэтому там upsert. Здесь сезона нет,
    и таблица — чистая функция сырья за окно: строка, чьё сырьё вышло из окна, чей человек
    удалился или включил выключатель, обязана исчезнуть, а не замереть (§6 п.4: выпадение из
    охвата — удаление, не заморозка). Полная перестройка делает это по построению; частичная
    оставляла бы «вчерашние» строки у тех, кому сегодня нечего насчитать. Объём — юзеры ×
    магазины, магазинов десятки, одна транзакция с пересчётом категорий.
    """
    await session.execute(delete(UserStoreTaste))
    scores: dict[tuple[int, int], float] = {}
    for (uid, _pid), pair in shop_pairs.items():
        if pair["store"] is None:
            continue  # магазин снесён вместе с намерением-снимком — считать нечего
        key = (uid, int(pair["store"]))
        scores[key] = scores.get(key, 0.0) + pair["weight"] * _decay(at, pair["ts"])
    if not scores:
        return 0
    await session.execute(
        insert(UserStoreTaste).values(
            [
                {"user_id": uid, "store_id": store_id, "taste_score": score}
                for (uid, store_id), score in scores.items()
            ]
        )
    )
    return len(scores)


async def recompute_taste(
    session: AsyncSession, *, settings: Settings, now: datetime | None = None
) -> int:
    """Полный идемпотентный пересчёт user_category_taste из сырья за окно 90 дней (§3.2) +
    лесенка §12.3 джойнами deals/favorites/wardrobe_items. Возвращает число upsert-строк.

    Срезы сезонов ВНЕ текущего окна не трогаются — в этом вся сезонная память: сырьё умирает в
    90 дней, зимний вкус живёт в зимнем срезе. Python-агрегация осознанно: на альфе сырья
    десятки тысяч строк; set-based SQL — при росте (§12.1), не сейчас.
    """
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(days=settings.interaction_retention_days)

    # §6 п.4: выпадение из охвата = УДАЛЕНИЕ профиля, не заморозка. Первым шагом, чтобы
    # выпавший (сегодня это удалённый аккаунт, см. `_opted_users_subq`) не пережил ни одного
    # пересчёта.
    await session.execute(
        delete(UserCategoryTaste).where(UserCategoryTaste.user_id.not_in(_opted_users_subq()))
    )

    slices: dict[tuple[int, str, TasteSeason], dict[str, Any]] = {}

    def _slice(uid: int, cat: str, season: TasteSeason, group: str) -> dict[str, Any]:
        return slices.setdefault(
            (uid, cat, season),
            {
                "group_key": group,
                "n_fav": 0,
                "n_skip": 0,
                "dwell_sum": 0.0,
                "dwell_n": 0,
                "zoom_n": 0,
                "ladder": dict.fromkeys(
                    ("favorited", "requested", "completed", "wardrobe", "cancelled", "disputed"), 0
                ),
                "taste_score": 0.0,
            },
        )

    # 1) Доли решений из сырья (FAVORITE/SKIP; UNFAVORITE — след сожаления, в знаменатель
    # решений не входит — его вклад в лесенку косвенный: снятый лайк уносит строку favorites).
    raw_rows = (
        await session.execute(
            select(
                ItemInteraction.user_id,
                ItemInteraction.category_key,
                ItemInteraction.group_key,
                ItemInteraction.outcome,
                ItemInteraction.dwell_ms,
                ItemInteraction.zoomed,
                ItemInteraction.created_at,
            ).where(
                ItemInteraction.created_at >= cutoff,
                ItemInteraction.outcome != InteractionOutcome.UNFAVORITE,
                ItemInteraction.user_id.in_(_opted_users_subq()),
            )
        )
    ).all()
    for row in raw_rows:
        s = _slice(row.user_id, row.category_key, _season_of(_utc(row.created_at)), row.group_key)
        if row.outcome == InteractionOutcome.FAVORITE:
            s["n_fav"] += 1
        else:
            s["n_skip"] += 1
        if row.dwell_ms is not None:
            s["dwell_sum"] += row.dwell_ms
            s["dwell_n"] += 1
        if row.zoomed:
            s["zoom_n"] += 1

    # 2) Лесенка §12.3: глубочайшая стадия на пару (user, item). Источники — favorites + deals
    # (получательница) + wardrobe_items(FEED_ITEM), все в окне 90д, только opted-in.
    pairs: dict[tuple[int, int], dict[str, Any]] = {}
    fav_rows = (
        await session.execute(
            select(
                Favorite.user_id,
                Favorite.item_id,
                Favorite.created_at,
                Category.key,
                Category.group_key,
            )
            .join(Item, Item.id == Favorite.item_id)
            .join(Category, Category.id == Item.category_id)
            .where(Favorite.created_at >= cutoff, Favorite.user_id.in_(_opted_users_subq()))
        )
    ).all()
    for r in fav_rows:
        pairs[(r.user_id, r.item_id)] = {
            "stage": "favorited",
            "weight": _W_FAVORITE,
            "ts": _utc(r.created_at),
            "cat": r.key,
            "group": r.group_key,
        }

    deal_rows = (
        await session.execute(
            select(
                Deal.receiver_id,
                Deal.item_id,
                Deal.status,
                Deal.cancelled_by,
                Deal.accepted_at,
                Deal.created_at,
                Deal.settled_at,
                Deal.cancelled_at,
                Deal.disputed_at,
                Category.key,
                Category.group_key,
            )
            .join(Item, Item.id == Deal.item_id)
            .join(Category, Category.id == Item.category_id)
            .where(Deal.created_at >= cutoff, Deal.receiver_id.in_(_opted_users_subq()))
            # Пар с несколькими сделками (ре-реквест после CANCELLED) — вердикт у ПОСЛЕДНЕЙ
            # цепочки: старый отказ не сторнирует новую завершённую сделку.
            .order_by(Deal.created_at)
        )
    ).all()
    for d in deal_rows:
        key = (d.receiver_id, d.item_id)
        if d.status == DealStatus.COMPLETED:
            # ⚠️ §12.3: джойн — по deals.status = COMPLETED. Терминала HANDED_OVER у СДЕЛКИ нет,
            # это статус ВЕЩИ (deal_service ставит его вещи при COMPLETED).
            stage, weight, ts = "completed", _W_COMPLETED, _utc(d.settled_at or d.created_at)
        elif d.status == DealStatus.DISPUTED:
            stage, weight, ts = "disputed", _W_DISPUTED, _utc(d.disputed_at or d.created_at)
        elif (
            d.status == DealStatus.CANCELLED
            and d.accepted_at is not None
            and d.cancelled_by == d.receiver_id
        ):
            # Сторно: отказ ПОСЛЕ AGREED руками получательницы гасит позитив своей цепочки —
            # вердикт пары −2, а не (+3 − 2). Отмена дарителем / таймаут / отказ на REQUESTED —
            # не метка вовсе (решение giver'а), пара остаётся на своей позитивной стадии.
            stage, weight, ts = "cancelled", _W_CANCELLED, _utc(d.cancelled_at or d.created_at)
        else:
            stage, weight, ts = "requested", _W_REQUESTED, _utc(d.created_at)
        # Сделки идут по created_at ASC → вердикт пары остаётся за ПОСЛЕДНЕЙ цепочкой (ре-реквест
        # после CANCELLED — новая цепочка: старый отказ не сторнирует её, и наоборот). Живая/
        # завершённая сделка всегда последняя по построению (uq_deal_live_item: слот один).
        pairs[key] = {
            "stage": stage,
            "weight": weight,
            "ts": ts,
            "cat": d.key,
            "group": d.group_key,
        }

    wardrobe_rows = (
        await session.execute(
            select(WardrobeItem.user_id, WardrobeItem.item_id, WardrobeItem.created_at).where(
                WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
                WardrobeItem.item_id.is_not(None),
                WardrobeItem.created_at >= cutoff,
                WardrobeItem.user_id.in_(_opted_users_subq()),
            )
        )
    ).all()
    for w in wardrobe_rows:
        key = (w.user_id, w.item_id)
        pair = pairs.get(key)
        # +8 ТОЛЬКО поверх завершённой сделки («забрала И в гардероб»): импорт в шкаф без
        # сделки — закладка, а не «реально носит» (add_feed_item пускает любую видимую вещь).
        if pair is not None and pair["stage"] == "completed":
            pair["stage"], pair["weight"], pair["ts"] = "wardrobe", _W_WARDROBE, _utc(w.created_at)

    # 2б) Лесенка ленты магазинов (§4). Отдельный словарь пар: id товара и id вещи живут в
    # РАЗНЫХ таблицах, и общий ключ `(user, id)` склеил бы чужие сущности по совпадению чисел.
    # Категория берётся у товара, группа — из справочника по её ключу (у товара группы нет).
    # Охват — `_shop_scope_subq` (сегодня = живые аккаунты, см. докстринг).
    # `store` в паре — для вкуса по магазину (`_rebuild_store_taste`, фаза B).
    shop_pairs: dict[tuple[int, int | str], dict[str, Any]] = {}
    shop_scope = _shop_scope_subq()

    shop_fav_rows = (
        await session.execute(
            select(
                ShopFavorite.user_id,
                ShopFavorite.product_id,
                ShopFavorite.created_at,
                ShopProduct.store_id,
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(ShopFavorite.created_at >= cutoff, ShopFavorite.user_id.in_(shop_scope))
        )
    ).all()
    for sf in shop_fav_rows:
        shop_pairs[(sf.user_id, sf.product_id)] = {
            "weight": _W_SHOP_FAVORITE,
            "ts": _utc(sf.created_at),
            "cat": sf.key,
            "group": sf.group_key,
            "store": sf.store_id,
        }

    shop_skip_rows = (
        await session.execute(
            select(
                ShopSwipeLeft.user_id,
                ShopSwipeLeft.product_id,
                ShopSwipeLeft.created_at,
                ShopProduct.store_id,
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == ShopSwipeLeft.product_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(ShopSwipeLeft.created_at >= cutoff, ShopSwipeLeft.user_id.in_(shop_scope))
        )
    ).all()
    for sk in shop_skip_rows:
        # Скип не перебивает сердце: сохранённый и потом скрытый товар — это «нравится, но не
        # сейчас», а не отказ от категории.
        shop_pairs.setdefault(
            (sk.user_id, sk.product_id),
            {
                "weight": _W_SHOP_SKIP,
                "ts": _utc(sk.created_at),
                "cat": sk.key,
                "group": sk.group_key,
                "store": sk.store_id,
            },
        )

    shop_wardrobe_rows = (
        await session.execute(
            select(
                WardrobeItem.user_id,
                WardrobeItem.shop_product_id,
                WardrobeItem.created_at,
                ShopProduct.store_id,
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == WardrobeItem.shop_product_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(
                WardrobeItem.source_type == WardrobeSourceType.SHOP_PRODUCT,
                WardrobeItem.shop_product_id.is_not(None),
                WardrobeItem.created_at >= cutoff,
                WardrobeItem.user_id.in_(shop_scope),
            )
        )
    ).all()
    for sw in shop_wardrobe_rows:
        # Гардероб перебивает и сердце, и скип; выше него — только уход в магазин (ниже).
        shop_pairs[(sw.user_id, sw.shop_product_id)] = {
            "weight": _W_SHOP_WARDROBE,
            "ts": _utc(sw.created_at),
            "cat": sw.key,
            "group": sw.group_key,
            "store": sw.store_id,
        }

    # Уход в магазин (фаза B, D-0.49): самая глубокая стадия лесенки магазинов — перебивает и
    # гардероб, и сердце, и скип. Категория и магазин — СНИМОК с намерения, а не джойн на живой
    # товар: карточку могли снять, а намерение своей категории не теряет.
    # Товара у намерения нет — только `product_token`, HMAC пары (человек, товар) (security
    # 24.09, M-1, `models/shop_out_intent.py`). Склейка с сердцем/скипом/гардеробом того же
    # товара — через тот же токен, посчитанный от их пар; не нашёлся — ключом служит сам токен
    # (строка с int-id товаров не пересечётся), и повторные уходы к одному товару всё равно одна
    # пара (лесенка, не сумма). Строки до миграции без токена — отрицательным id намерения.
    # Порядок по created_at (сутки) оставляет самый свежий день, он же тяжелее после затухания.
    # Джойн на категорию — LEFT: намерение без снимка категории всё ещё говорит про магазин.
    intent_rows = (
        await session.execute(
            select(
                ShopOutIntent.id,
                ShopOutIntent.user_id,
                ShopOutIntent.product_token,
                ShopOutIntent.store_id,
                ShopOutIntent.created_at,
                Category.key,
                Category.group_key,
            )
            .outerjoin(Category, Category.key == ShopOutIntent.category_key)
            .where(ShopOutIntent.created_at >= cutoff, ShopOutIntent.user_id.in_(shop_scope))
            .order_by(ShopOutIntent.created_at)
        )
    ).all()
    intent_users = {oi.user_id for oi in intent_rows}
    token_to_pair: dict[str, tuple[int, int | str]] = {
        product_token(settings.jwt_secret, user_id=uid, product_id=pid): (uid, pid)
        for (uid, pid) in shop_pairs
        if uid in intent_users and isinstance(pid, int)
    }
    for oi in intent_rows:
        pair_key: tuple[int, int | str] = (
            (oi.user_id, -oi.id)
            if oi.product_token is None
            else token_to_pair.get(oi.product_token, (oi.user_id, oi.product_token))
        )
        shop_pairs[pair_key] = {
            "weight": _W_SHOP_OUT,
            "ts": _utc(oi.created_at),
            "cat": oi.key,
            "group": oi.group_key,
            "store": oi.store_id,
        }

    for (uid, _iid), pair in pairs.items():
        s = _slice(uid, pair["cat"], _season_of(pair["ts"]), pair["group"])
        s["ladder"][pair["stage"]] += 1
        s["taste_score"] += pair["weight"] * _decay(at, pair["ts"])

    # Счётчики лесенки (`ladder_*`) — про Даром, и сигналы магазинов в них НЕ пишутся: колонки
    # называют стадии сделки, которых у товара не бывает. В общий профиль уходит только
    # `taste_score` — ровно то, что читает ранжирование обеих лент.
    for (uid, _pid), pair in shop_pairs.items():
        if pair["cat"] is None:
            continue  # намерение без снимка категории — только во вкус по магазину
        s = _slice(uid, pair["cat"], _season_of(pair["ts"]), pair["group"])
        s["taste_score"] += pair["weight"] * _decay(at, pair["ts"])

    # 2в) Вкус по магазину (фаза B) — из тех же пар, ДО раннего выхода ниже: у человека может не
    # быть ни одного среза по категории, а строки `user_store_taste` вне охвата снести всё равно
    # надо. Число строк — в лог (контракт возврата этой функции — счётчик категорий).
    store_rows = await _rebuild_store_taste(session, shop_pairs, at)
    _log.info("feed-signals: store taste rebuilt, rows=%d", store_rows)

    if not slices:
        return 0

    # 3) Upsert (пересчёт, не инкремент — идемпотентен; §3.2).
    alpha, beta = settings.taste_prior_alpha, settings.taste_prior_beta
    payload = []
    for (uid, cat, season), s in slices.items():
        n = s["n_fav"] + s["n_skip"]
        payload.append(
            {
                "user_id": uid,
                "category_key": cat,
                "season": season,
                "group_key": s["group_key"],
                "favorite_rate": (s["n_fav"] + alpha) / (n + alpha + beta),
                "skip_rate": (s["n_skip"] + beta) / (n + alpha + beta),
                "dwell_avg_ms": (s["dwell_sum"] / s["dwell_n"]) if s["dwell_n"] else None,
                "zoom_rate": (s["zoom_n"] / n) if n else 0.0,
                "sample_count": n,
                "ladder_favorited": s["ladder"]["favorited"],
                "ladder_requested": s["ladder"]["requested"],
                "ladder_completed": s["ladder"]["completed"],
                "ladder_wardrobe": s["ladder"]["wardrobe"],
                "ladder_cancelled": s["ladder"]["cancelled"],
                "ladder_disputed": s["ladder"]["disputed"],
                "taste_score": s["taste_score"],
            }
        )
    stmt = pg_insert(UserCategoryTaste).values(payload)
    update_cols = {
        c: getattr(stmt.excluded, c)
        for c in (
            "group_key",
            "favorite_rate",
            "skip_rate",
            "dwell_avg_ms",
            "zoom_rate",
            "sample_count",
            "ladder_favorited",
            "ladder_requested",
            "ladder_completed",
            "ladder_wardrobe",
            "ladder_cancelled",
            "ladder_disputed",
            "taste_score",
        )
    }
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["user_id", "category_key", "season"], set_=update_cols
        )
    )
    return len(payload)


# ── Ретеншн (§3.3 + §12.1 legal) ────────────────────────────────────────────────────────────


async def null_stale_positions(
    sm: async_sessionmaker[AsyncSession], *, days: int, batch: int
) -> int:
    """§12.1 legal: position/session_seq + deck-пара explore/deck_position NULL-яются через 14
    дней — позиционные данные исчерпывают цель раньше строки. Батчами (.limit() в цикле, образец
    purge_chats): таблица — будущая крупнейшая, одиночный UPDATE держал бы локи минутами."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    total = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session, session.begin():
            ids = (
                await session.scalars(
                    select(ItemInteraction.id)
                    .where(
                        ItemInteraction.created_at < cutoff,
                        or_(
                            ItemInteraction.position.is_not(None),
                            ItemInteraction.session_seq.is_not(None),
                            ItemInteraction.explore.is_not(None),
                            ItemInteraction.deck_position.is_not(None),
                        ),
                    )
                    .limit(batch)
                )
            ).all()
            if ids:
                await session.execute(
                    update(ItemInteraction)
                    .where(ItemInteraction.id.in_(ids))
                    .values(position=None, session_seq=None, explore=None, deck_position=None)
                )
        total += len(ids)
        if len(ids) < batch:
            return total
    _log.warning("feed-signals: position-null pass hit the batch cap, tail left for tomorrow")
    return total


async def purge_item_interactions(
    sm: async_sessionmaker[AsyncSession], *, days: int, batch: int
) -> int:
    """§3.3: сырьё живёт 90 дней. Батчами (.limit() в цикле, образец purge_chats) — §12.1 прямо
    предупреждает, что cleanup_swipe_lefts (одиночный DELETE) образцом здесь НЕ годится."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    total = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session, session.begin():
            ids = (
                await session.scalars(
                    select(ItemInteraction.id)
                    .where(ItemInteraction.created_at < cutoff)
                    .limit(batch)
                )
            ).all()
            if ids:
                await session.execute(delete(ItemInteraction).where(ItemInteraction.id.in_(ids)))
        total += len(ids)
        if len(ids) < batch:
            return total
    _log.warning("feed-signals: purge pass hit the batch cap, tail left for tomorrow")
    return total


async def recompute_taste_profiles(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Ночной крон 03:20 (§3.2/§3.3). Порядок жёсткий: сначала агрегация из сырья, ПОТОМ ретеншн
    того же сырья — purge вторым шагом ВНУТРИ джоба, не отдельным cron-слотом (§3.3: слот
    retention.py 03:00 снёс бы сырьё раньше пересчёта).

    Гейт по `feed_signals_enabled` (гейт-прогон 2026-08-30, HIGH). Крон зарегистрирован
    безусловно, а слова `feed_signals_enabled` в этом файле не было вовсе — и это дырявило
    мастер-флаг ровно наполовину. Труба C (запись сырья) за флагом стояла, а пересчёт брал
    исходники ИЗ ДРУГИХ МЕСТ: `favorites`, `deals`, `wardrobe_items` существуют независимо от
    сбора сигналов и наполняются продуктом всегда. То есть при выключенном флаге — а он и есть
    единственный юридический предохранитель D-127 до появления текста в политике — сервис всё
    равно строил пер-юзерный профиль вкуса каждому.

    ⚠️ Если флаг когда-то был ВКЛЮЧЁН, а потом выключен, вместе с агрегацией останавливается и
    ретеншн уже записанного сырья (оба шага живут в этой джобе). Такое сырьё надо снести разово
    руками: `purge_item_interactions(SessionFactory, days=0, batch=...)`. Ставить ретеншн
    выше самого гейта нельзя: пересчёт из внешних источников — это и есть то, что флаг
    обязан останавливать.
    """
    _ = ctx
    settings = get_settings()
    if not settings.feed_signals_enabled:
        return {"taste_upserted": 0, "positions_nulled": 0, "interactions_purged": 0}
    async with SessionFactory() as session, session.begin():
        upserted = await recompute_taste(session, settings=settings)
    nulled = await null_stale_positions(
        SessionFactory,
        days=settings.interaction_position_ttl_days,
        batch=settings.retention_batch_size,
    )
    purged = await purge_item_interactions(
        SessionFactory,
        days=settings.interaction_retention_days,
        batch=settings.retention_batch_size,
    )
    return {"taste_upserted": upserted, "positions_nulled": nulled, "interactions_purged": purged}


# ── COEC-baseline (§12.1) ───────────────────────────────────────────────────────────────────


async def compute_coec_baseline(session: AsyncSession, r: Redis) -> dict[str, int]:
    """Baseline favorite-rate по бакетам session_seq (1–10 / 11–30 / 31+) — позиционная
    коррекция COEC, не ML (§12.1): смещение в свайп-колоде — усталость по глубине сессии.
    Потребитель (norm_rate = факт/ожидание) — фаза 3/4, здесь только счёт и Valkey-хэш.
    ε-показы (explore=true, волна 2) исключаются: они по построению не соответствуют вкусу."""
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=settings.coec_baseline_window_days)
    rows = (
        await session.execute(
            select(ItemInteraction.session_seq, ItemInteraction.outcome).where(
                ItemInteraction.session_seq.is_not(None),
                ItemInteraction.created_at >= cutoff,
                ItemInteraction.outcome != InteractionOutcome.UNFAVORITE,
                ItemInteraction.explore.is_not(True),  # NULL (legacy) и false проходят
            )
        )
    ).all()
    counts: dict[str, list[int]] = {name: [0, 0] for name, _lo, _hi in _COEC_BUCKETS}  # [fav, n]
    for seq, outcome in rows:
        for name, lo, hi in _COEC_BUCKETS:
            if seq >= lo and (hi is None or seq <= hi):
                counts[name][1] += 1
                if outcome == InteractionOutcome.FAVORITE:
                    counts[name][0] += 1
                break
    mapping: dict[str, str] = {"computed_at": datetime.now(UTC).isoformat()}
    for name, (fav, n) in counts.items():
        mapping[f"n:{name}"] = str(n)
        mapping[f"rate:{name}"] = f"{(fav / n):.6f}" if n else ""
    pipe = r.pipeline(transaction=False)
    pipe.delete(COEC_BASELINE_KEY)
    pipe.hset(COEC_BASELINE_KEY, mapping=mapping)
    await pipe.execute()
    return {"coec_rows": len(rows)}


async def recompute_coec_baseline(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Недельный крон (ctx unused)."""
    _ = ctx
    async with SessionFactory() as session:
        return await compute_coec_baseline(session, redis)
