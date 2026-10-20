"""ARQ-джобы поведенческих сигналов ленты (docs/architecture/feed-signals.md).

Три задачи:
- `flush_signal_aggregates` (5 мин) — слить Valkey-буферы трубы A (dwell/zoom) в колонки Item
  (RENAME-swap, паттерн `flush_impressions`);
- `recompute_taste_profiles` (03:20 — свой слот: heal-крон идёт в 03:15, retention в 03:00) —
  полный пересчёт агрегата вкуса из сырья за 90 дней (§3.2) + лесенка глубоких исходов (§12.3),
  затем ВТОРЫМ ШАГОМ ретеншн сырья (§3.3: purge внутри того же джоба, не отдельным cron-слотом —
  наследование слота retention.py поставило бы purge ДО агрегации и снесло сырьё раньше
  пересчёта). Ретеншн стоит в `finally` (M16): упавший пересчёт его не отменяет;
- `recompute_coec_baseline` (еженедельно) — baseline favorite-rate по бакетам session_seq
  (§12.1, позиционная коррекция COEC, не ML).

Ретеншн — батчами по образцу `purge_chats` (`.limit()` В ЦИКЛЕ): §12.1 прямо предупреждает, что
`cleanup_swipe_lefts` (одиночный DELETE) образцом для этих объёмов НЕ годится — это будущая
крупнейшая таблица проекта.

Мастер-флаг `feed_signals_enabled` (§6) держит ОБЕ половины петли: запись сырья — в
`feed_signal_service`, ночной пересчёт профиля — в `recompute_taste_profiles` (см. его докстринг:
до 2026-08-30 гейта здесь не было, и профиль строился всем даже при выключенном сборе). Ретеншн
сырья флагом НЕ держится (ревью 25.09): удаление в срок идёт всегда.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, Select, and_, case, delete, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    InteractionOutcome,
    ShopInteractionOutcome,
    ShopPlacement,
    TasteLane,
    TasteSeason,
    WardrobeSourceType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import POSITION_COLUMNS as ITEM_POSITION_COLUMNS
from app.models.item_interaction import ItemInteraction
from app.models.new_accent import ShopView
from app.models.shop import ShopFavorite, ShopProduct, ShopStore, ShopSwipeLeft
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent, product_token
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_feature_taste import UserFeatureTaste
from app.models.user_store_taste import UserStoreTaste
from app.models.wardrobe_item import WardrobeItem
from app.services import feed_profile, feed_signal_service

_log = logging.getLogger(__name__)

# Предохранитель батч-циклов: 4000 × retention_batch_size(500) = 2 млн строк за прогон — с
# запасом больше суточного прироста даже @10k DAU (§12.1); хвост доберёт завтрашний прогон.
_MAX_BATCHES = 4000

# §12.1: недельный COEC-baseline живёт в Valkey (крошечный: 4 бакета), потребители фазы 3/4
# читают его для norm_rate(вещь) = факт / ожидание-по-бакету.
COEC_BASELINE_KEY = feed_profile.COEC_BASELINE_KEY
_COEC_BUCKETS: list[tuple[str, int, int | None]] = [
    ("1_10", 0, 10),
    ("11_30", 11, 30),
    ("31_60", 31, 60),
    ("61_plus", 61, None),
]
#: Ниже стольких показов в бакете новое значение не пишем — держим прежнее (гейт data-scientist
#: 20.10): на старте вертикальной ленты иначе фактор стал бы 1,0 или шумом. Константа, не env.
COEC_MIN_N = 200
#: Security 20.10 (M-1): потолок вклада одного человека в бакет за окно. ε-показов у живого
#: человека за неделю — единицы на бакет; 30 — вчетверо меньше порога `COEC_MIN_N`.
COEC_USER_BUCKET_CAP = 30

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
# H5 (план ленты 25.09): для доли «наблюдалось/ожидалось» скип — это показ с исходом 0 и весом 1,
# а не минус. `_W_SHOP_SKIP` выше остаётся только legacy-колонке `taste_score`, которую ранжирование
# больше не читает. Быстрый скип ×1,5 — после Цели 13 (legal), до того скип = 1.
_W_SHOP_SKIP_DECISION = 1.0
_DECAY_HALFLIFE_DAYS = 30.0  # затухание 2^(−age_days/30); сырьё 90д ⇒ хвост весит 0.125·w
# M16: строк на один INSERT. Срез вкуса — 23 колонки, asyncpg держит не больше 32 767 параметров:
# одним INSERT джоба падала уже на 2048 срезах. Батч дополнительно режется по ширине строки
# (`_batches`), чтобы новые колонки не вернули падение молча: при 33+ колонках 1000 строк уже не
# влезают.
_UPSERT_BATCH = 1000
_PG_MAX_PARAMS = 32_767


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


def _shop_branch() -> ColumnElement[str]:
    """Ветка товара, как её видит лента (`shop_service._visible_where`): `attrs.branch`, а без него
    — по размещению магазина. Нужна линии профиля (K-LEAK): детский товар пишет KIDS_SHOP."""
    return func.coalesce(
        ShopProduct.attrs["branch"].astext,
        case((ShopStore.placement == ShopPlacement.KIDS, "kids"), else_="women"),
    )


@dataclass(frozen=True, slots=True)
class _Decision:
    """Одно решение по паре (человек, вещь/товар) — единица H5. `w` — вес важности стадии, `y` —
    исход (1 — позитив, 0 — показ без позитива), `mult` — понижение (скип под фильтром, M14).
    `src` — источник для личной базы r_u (Даром и Shop раздельно)."""

    uid: int
    src: str  # "darom" | "shop"
    lane: TasteLane
    cat: str | None
    group: str | None
    store: int | None
    ts: datetime
    w: float
    y: float
    mult: float = 1.0


_SRC_DAROM = "darom"
_SRC_SHOP = "shop"


def _stage_decision(stage: str) -> tuple[float, float] | None:
    """(w, y) стадии лесенки Даром для H5. Спор — про экземпляр и дарителя, не про вкус (как и
    отмена дарителем, которая сюда вовсе не доходит): решения нет."""
    return {
        "favorited": (_W_FAVORITE, 1.0),
        "requested": (_W_REQUESTED, 1.0),
        "completed": (_W_COMPLETED, 1.0),
        "wardrobe": (_W_WARDROBE, 1.0),
        "cancelled": (-_W_CANCELLED, 0.0),  # отказ получательницы: исход 0 с весом 2
    }.get(stage)


def _occurrence_anchor(season: TasteSeason, year: int, at: datetime) -> datetime:
    """Затухание среза считается от конца его захода, а не от «сейчас» (SEAS): зимний срез,
    замороженный в марте, в декабре должен весить столько же, сколько весил в конце февраля."""
    return min(at, season.end(year))


def _horizon_min_year(season: TasteSeason, at: datetime) -> int:
    """Самый старый год захода `season`, который ещё хранится: текущий заход и прошлогодний того
    же сезона (сезонная память), остальное старше — мёртвые срезы (SEAS)."""
    cur = TasteSeason.of(at)
    horizon = cur.start(TasteSeason.year_of(at) - 1)
    year = horizon.year - 1
    while season.start(year) < horizon:
        year += 1
    return year


async def _collect_decisions(
    session: AsyncSession, *, settings: Settings, at: datetime, cutoff: datetime
) -> tuple[list[_Decision], dict[tuple[int, str, TasteSeason, int, TasteLane], dict[str, Any]]]:
    """Все решения окна + legacy-срезы (доли, dwell, лесенка, `taste_score`), которые пишутся
    по-прежнему, но ранжированием больше не читаются (H5)."""
    legacy: dict[tuple[int, str, TasteSeason, int, TasteLane], dict[str, Any]] = {}

    def _slice(uid: int, cat: str, ts: datetime, group: str, lane: TasteLane) -> dict[str, Any]:
        season = _season_of(ts)
        return legacy.setdefault(
            (uid, cat, season, TasteSeason.year_of(ts), lane),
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

    decisions: list[_Decision] = []

    # 1) Сырьё Даром. Доли решений (legacy) — по FAVORITE/SKIP; UNFAVORITE в знаменатель не
    # входит. Для H5 запоминаем ПОСЛЕДНЕЕ решение по паре (user, item): оно становится решением
    # пары, если у неё нет стадии лесенки (скип; лайк снятой хозяйкой вещи, чью закладку снесли).
    raw_rows = (
        await session.execute(
            select(
                ItemInteraction.id,
                ItemInteraction.user_id,
                ItemInteraction.item_id,
                ItemInteraction.category_key,
                ItemInteraction.group_key,
                ItemInteraction.outcome,
                ItemInteraction.dwell_ms,
                ItemInteraction.zoomed,
                ItemInteraction.created_at,
            )
            .where(
                ItemInteraction.created_at >= cutoff,
                ItemInteraction.user_id.in_(_opted_users_subq()),
            )
            .order_by(ItemInteraction.created_at, ItemInteraction.id)
        )
    ).all()
    last_raw: dict[tuple[int, int], Any] = {}
    for row in raw_rows:
        ts = _utc(row.created_at)
        if row.outcome != InteractionOutcome.UNFAVORITE:
            s = _slice(
                row.user_id, row.category_key, ts, row.group_key, TasteLane.for_darom(row.group_key)
            )
            if row.outcome == InteractionOutcome.FAVORITE:
                s["n_fav"] += 1
            else:
                s["n_skip"] += 1
            if row.dwell_ms is not None:
                s["dwell_sum"] += row.dwell_ms
                s["dwell_n"] += 1
            if row.zoomed:
                s["zoom_n"] += 1
        # Вещь удалена (item_id SET NULL) — склеить с парой нечем, ключ — сама строка.
        key = (row.user_id, row.item_id if row.item_id is not None else -row.id)
        last_raw[key] = row

    # 2) Лесенка §12.3: глубочайшая стадия на пару (user, item). Источники — favorites + deals
    # (получательница) + wardrobe_items(FEED_ITEM), все в окне 90д, только живые аккаунты.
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

    for (uid, _iid), pair in pairs.items():
        lane = TasteLane.for_darom(pair["group"])
        s = _slice(uid, pair["cat"], pair["ts"], pair["group"], lane)
        s["ladder"][pair["stage"]] += 1
        s["taste_score"] += pair["weight"] * _decay(at, pair["ts"])
        wy = _stage_decision(pair["stage"])
        if wy is not None:
            decisions.append(
                _Decision(
                    uid=uid,
                    src=_SRC_DAROM,
                    lane=lane,
                    cat=pair["cat"],
                    group=pair["group"],
                    store=None,
                    ts=pair["ts"],
                    w=wy[0],
                    y=wy[1],
                )
            )
    # Пары без стадии лесенки — последним решением из сырья (H5: скип — показ с исходом 0).
    for key, row in last_raw.items():
        if key in pairs or row.outcome == InteractionOutcome.UNFAVORITE:
            continue
        decisions.append(
            _Decision(
                uid=row.user_id,
                src=_SRC_DAROM,
                lane=TasteLane.for_darom(row.group_key),
                cat=row.category_key,
                group=row.group_key,
                store=None,
                ts=_utc(row.created_at),
                w=1.0,
                y=1.0 if row.outcome == InteractionOutcome.FAVORITE else 0.0,
            )
        )

    # 2б) Лесенка ленты магазинов (§4). Отдельный словарь пар: id товара и id вещи живут в
    # РАЗНЫХ таблицах, и общий ключ `(user, id)` склеил бы чужие сущности по совпадению чисел.
    # Категория берётся у товара, группа — из справочника по её ключу (у товара группы нет).
    # Охват — `_shop_scope_subq` (сегодня = живые аккаунты, см. докстринг).
    # `store` в паре — для вкуса по магазину; `lane` — по ветке товара (K-LEAK).
    shop_pairs: dict[tuple[int, int | str], dict[str, Any]] = {}
    shop_scope = _shop_scope_subq()
    branch = _shop_branch()

    shop_fav_rows = (
        await session.execute(
            select(
                ShopFavorite.user_id,
                ShopFavorite.product_id,
                ShopFavorite.created_at,
                ShopProduct.store_id,
                branch.label("branch"),
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(ShopFavorite.created_at >= cutoff, ShopFavorite.user_id.in_(shop_scope))
        )
    ).all()
    for sf in shop_fav_rows:
        shop_pairs[(sf.user_id, sf.product_id)] = {
            "weight": _W_SHOP_FAVORITE,
            "w": _W_SHOP_FAVORITE,
            "y": 1.0,
            "mult": 1.0,
            "ts": _utc(sf.created_at),
            "cat": sf.key,
            "group": sf.group_key,
            "store": sf.store_id,
            "lane": TasteLane.for_shop(sf.branch, sf.group_key),
        }

    shop_skip_rows = (
        await session.execute(
            select(
                ShopSwipeLeft.user_id,
                ShopSwipeLeft.product_id,
                ShopSwipeLeft.created_at,
                ShopSwipeLeft.filtered,
                ShopProduct.store_id,
                branch.label("branch"),
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == ShopSwipeLeft.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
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
                "w": _W_SHOP_SKIP_DECISION,
                "y": 0.0,
                # M14: отказ под фильтром — «не это из отобранного», а не «не люблю категорию».
                "mult": settings.taste_filtered_skip_w if sk.filtered else 1.0,
                "ts": _utc(sk.created_at),
                "cat": sk.key,
                "group": sk.group_key,
                "store": sk.store_id,
                "lane": TasteLane.for_shop(sk.branch, sk.group_key),
            },
        )

    shop_wardrobe_rows = (
        await session.execute(
            select(
                WardrobeItem.user_id,
                WardrobeItem.shop_product_id,
                WardrobeItem.created_at,
                ShopProduct.store_id,
                branch.label("branch"),
                Category.key,
                Category.group_key,
            )
            .join(ShopProduct, ShopProduct.id == WardrobeItem.shop_product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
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
            "w": _W_SHOP_WARDROBE,
            "y": 1.0,
            "mult": 1.0,
            "ts": _utc(sw.created_at),
            "cat": sw.key,
            "group": sw.group_key,
            "store": sw.store_id,
            "lane": TasteLane.for_shop(sw.branch, sw.group_key),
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
    # Линия — по ветке склеенной пары, иначе по размещению магазина и группе снимка.
    intent_rows = (
        await session.execute(
            select(
                ShopOutIntent.id,
                ShopOutIntent.user_id,
                ShopOutIntent.product_token,
                ShopOutIntent.store_id,
                ShopOutIntent.created_at,
                ShopStore.placement,
                Category.key,
                Category.group_key,
            )
            .outerjoin(Category, Category.key == ShopOutIntent.category_key)
            .outerjoin(ShopStore, ShopStore.id == ShopOutIntent.store_id)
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
        known = shop_pairs.get(pair_key)
        lane = (
            known["lane"]
            if known is not None
            else TasteLane.for_shop(
                "kids" if oi.placement == ShopPlacement.KIDS else None, oi.group_key
            )
        )
        shop_pairs[pair_key] = {
            "weight": _W_SHOP_OUT,
            "w": _W_SHOP_OUT,
            "y": 1.0,
            "mult": 1.0,
            "ts": _utc(oi.created_at),
            "cat": oi.key,
            "group": oi.group_key,
            "store": oi.store_id,
            "lane": lane,
        }

    for (uid, _pid), pair in shop_pairs.items():
        decisions.append(
            _Decision(
                uid=uid,
                src=_SRC_SHOP,
                lane=pair["lane"],
                cat=pair["cat"],
                group=pair["group"],
                store=pair["store"],
                ts=pair["ts"],
                w=pair["w"],
                y=pair["y"],
                mult=pair["mult"],
            )
        )
        # Счётчики лесенки (`ladder_*`) — про Даром, и сигналы магазинов в них НЕ пишутся: колонки
        # называют стадии сделки, которых у товара не бывает. Legacy `taste_score` — как раньше.
        if pair["cat"] is not None:
            s = _slice(uid, pair["cat"], pair["ts"], pair["group"], pair["lane"])
            s["taste_score"] += pair["weight"] * _decay(at, pair["ts"])

    return decisions, legacy


def _base_rates(
    decisions: list[_Decision], *, settings: Settings, at: datetime
) -> dict[tuple[int, str, TasteLane], float]:
    """Личная база r_u по (человек, источник, линия) — H5: «ожидалось» считается от неё, поэтому
    категория на уровне её обычной доли даёт lift ≈ 0, а не минус от одной частоты показов.
    Сглажена к популяционной базе источника и линии: r_u = (P + k·r_pop)/(E + k)."""
    user_pe: dict[tuple[int, str, TasteLane], list[float]] = {}
    pop_pe: dict[tuple[str, TasteLane], list[float]] = {}
    for d in decisions:
        dec = _decay(at, d.ts) * d.mult
        for acc in (
            user_pe.setdefault((d.uid, d.src, d.lane), [0.0, 0.0]),
            pop_pe.setdefault((d.src, d.lane), [0.0, 0.0]),
        ):
            acc[0] += d.w * d.y * dec
            acc[1] += d.w * dec
    pop = {
        key: (pe[0] / pe[1]) if pe[1] > 0 else settings.taste_base_rate_default
        for key, pe in pop_pe.items()
    }
    k = settings.taste_base_prior_n
    rates: dict[tuple[int, str, TasteLane], float] = {}
    for (uid, src, lane), (p, e) in user_pe.items():
        r_pop = pop[(src, lane)]
        rates[(uid, src, lane)] = (p + k * r_pop) / (e + k) if e + k > 0 else r_pop
    return rates


def _batches(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Строки INSERT пачками по `_UPSERT_BATCH`, но не больше, чем влезает в лимит параметров."""
    if not rows:
        return []
    size = max(1, min(_UPSERT_BATCH, _PG_MAX_PARAMS // max(len(r) for r in rows)))
    return [rows[i : i + size] for i in range(0, len(rows), size)]


async def _rebuild_store_taste(
    session: AsyncSession,
    decisions: list[_Decision],
    rates: dict[tuple[int, str, TasteLane], float],
    at: datetime,
) -> int:
    """Вкус по магазину (`user_store_taste`, фаза B): те же решения лесенки магазинов, суммой по
    `(user, lane, store)` — H5-числа p/e/ê/n и legacy `taste_score`. Возвращает число строк.

    Таблица перестраивается ЦЕЛИКОМ (DELETE всех строк + INSERT батчами), а не «снос вне охвата +
    upsert», как у `user_category_taste`. Разница по существу: у категорий срезы прошедших сезонов
    должны пережить пересчёт (сезонная память, §3.2). Здесь сезона нет, и таблица — чистая функция
    сырья за окно: строка, чьё сырьё вышло из окна или чей человек удалился, обязана исчезнуть, а
    не замереть (§6 п.4: выпадение из охвата — удаление, не заморозка).
    """
    await session.execute(delete(UserStoreTaste))
    rows: dict[tuple[int, TasteLane, int], dict[str, Any]] = {}
    for d in decisions:
        if d.src != _SRC_SHOP or d.store is None:
            continue  # магазин снесён вместе с намерением-снимком — считать нечего
        dec = _decay(at, d.ts)
        r = rows.setdefault(
            (d.uid, d.lane, d.store),
            {"taste_score": 0.0, "p": 0.0, "e": 0.0, "e_hat": 0.0, "n": 0.0},
        )
        legacy_w = _W_SHOP_SKIP if d.y == 0 else d.w
        r["taste_score"] += legacy_w * dec
        dec *= d.mult
        r["p"] += d.w * d.y * dec
        r["e"] += d.w * dec
        r["e_hat"] += d.w * dec * rates[(d.uid, d.src, d.lane)]
        r["n"] += dec
    payload = [
        {"user_id": uid, "lane": lane, "store_id": store_id, **vals}
        for (uid, lane, store_id), vals in rows.items()
    ]
    for chunk in _batches(payload):
        await session.execute(insert(UserStoreTaste).values(chunk))
    return len(payload)


async def recompute_taste(
    session: AsyncSession, *, settings: Settings, now: datetime | None = None
) -> int:
    """Пересчёт user_category_taste из сырья за окно 90 дней (§3.2) + лесенка §12.3 джойнами
    deals/favorites/wardrobe_items и лесенка магазинов. Возвращает число записанных срезов.

    Какие срезы пишутся (SEAS, план ленты 25.09):
    - «живые» заходы — текущий и только что закончившийся (ещё `taste_season_freeze_days` после
      конца) — пересчитываются ЦЕЛИКОМ: DELETE + INSERT. Поэтому срез, у которого в окне не
      осталось ни одного решения (снятое сердце было единственным сигналом), исчезает, а не
      держит плюс навсегда;
    - замороженные заходы не трогаются вовсе: сырьё их начала уже вычищено ретеншном, и пересчёт
      подъедал бы срез до ≈0,125 величины. Строка замороженного захода только ДОБАВЛЯЕТСЯ, если
      её не было (первый пересчёт после миграции);
    - заходы старше прошлогоднего того же сезона — мёртвые срезы, удаляются.

    Upsert и вставки — батчами по `_UPSERT_BATCH` (M16): одним INSERT на 2048+ срезов asyncpg
    упирался в 32 767 параметров, джоба падала и утаскивала за собой ретеншн.
    Python-агрегация осознанно: на альфе сырья десятки тысяч строк; set-based SQL — при росте
    (§12.1), не сейчас.
    """
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(days=settings.interaction_retention_days)

    # §6 п.4: выпадение из охвата = УДАЛЕНИЕ профиля, не заморозка. Первым шагом, чтобы
    # выпавший (сегодня это удалённый аккаунт, см. `_opted_users_subq`) не пережил ни одного
    # пересчёта.
    await session.execute(
        delete(UserCategoryTaste).where(UserCategoryTaste.user_id.not_in(_opted_users_subq()))
    )

    decisions, legacy = await _collect_decisions(session, settings=settings, at=at, cutoff=cutoff)
    rates = _base_rates(decisions, settings=settings, at=at)

    # 2в) Вкус по магазину (фаза B) — из тех же решений, ДО разбора срезов: строки
    # `user_store_taste` вне охвата снести надо, даже когда срезов по категориям нет.
    store_rows = await _rebuild_store_taste(session, decisions, rates, at)
    _log.info("feed-signals: store taste rebuilt, rows=%d", store_rows)

    # 3) H5-числа по срезу. Затухание — от конца захода (`_occurrence_anchor`), а не от «сейчас».
    lift: dict[tuple[int, str, TasteSeason, int, TasteLane], list[float]] = {}
    groups: dict[tuple[int, str, TasteSeason, int, TasteLane], str] = {}
    for d in decisions:
        if d.cat is None:
            continue  # намерение без снимка категории — только во вкус по магазину
        season, year = _season_of(d.ts), TasteSeason.year_of(d.ts)
        key = (d.uid, d.cat, season, year, d.lane)
        dec = _decay(_occurrence_anchor(season, year, at), d.ts) * d.mult
        acc = lift.setdefault(key, [0.0, 0.0, 0.0, 0.0])
        acc[0] += d.w * d.y * dec
        acc[1] += d.w * dec
        acc[2] += d.w * dec * rates[(d.uid, d.src, d.lane)]
        acc[3] += dec
        groups.setdefault(key, d.group or d.cat.split("_")[0])

    cur_season, cur_year = TasteSeason.of(at), TasteSeason.year_of(at)
    live = {(cur_season, cur_year)}
    prev = cur_season.previous(cur_year)
    if at < cur_season.start(cur_year) + timedelta(days=settings.taste_season_freeze_days):
        live.add(prev)
    min_year = {season: _horizon_min_year(season, at) for season in TasteSeason}

    alpha, beta = settings.taste_prior_alpha, settings.taste_prior_beta
    live_payload: list[dict[str, Any]] = []
    frozen_payload: list[dict[str, Any]] = []
    for key in legacy.keys() | lift.keys():
        uid, cat, season, year, lane = key
        if year < min_year[season]:
            continue
        s = legacy.get(key)
        n = (s["n_fav"] + s["n_skip"]) if s else 0
        ladder = s["ladder"] if s else {}
        h5 = lift.get(key, [0.0, 0.0, 0.0, 0.0])
        row = {
            "user_id": uid,
            "lane": lane,
            "category_key": cat,
            "season": season,
            "season_year": year,
            "group_key": s["group_key"] if s else groups[key],
            "favorite_rate": ((s["n_fav"] if s else 0) + alpha) / (n + alpha + beta),
            "skip_rate": ((s["n_skip"] if s else 0) + beta) / (n + alpha + beta),
            "dwell_avg_ms": (s["dwell_sum"] / s["dwell_n"]) if s and s["dwell_n"] else None,
            "zoom_rate": (s["zoom_n"] / n) if s and n else 0.0,
            "sample_count": n,
            "ladder_favorited": ladder.get("favorited", 0),
            "ladder_requested": ladder.get("requested", 0),
            "ladder_completed": ladder.get("completed", 0),
            "ladder_wardrobe": ladder.get("wardrobe", 0),
            "ladder_cancelled": ladder.get("cancelled", 0),
            "ladder_disputed": ladder.get("disputed", 0),
            "taste_score": s["taste_score"] if s else 0.0,
            "p": h5[0],
            "e": h5[1],
            "e_hat": h5[2],
            "n": h5[3],
        }
        (live_payload if (season, year) in live else frozen_payload).append(row)

    # 4) Живые заходы — целиком заново (мёртвые срезы уходят сами), в охвате — все живые
    # аккаунты: у кого в окне ничего не осталось, у того срезов живого захода быть не должно.
    await session.execute(
        delete(UserCategoryTaste).where(
            or_(
                *(
                    and_(UserCategoryTaste.season == s_, UserCategoryTaste.season_year == y_)
                    for s_, y_ in live
                )
            )
        )
    )
    # Мёртвые срезы за горизонтом памяти (SEAS): старше прошлогоднего того же сезона.
    await session.execute(
        delete(UserCategoryTaste).where(
            or_(
                *(
                    and_(UserCategoryTaste.season == s_, UserCategoryTaste.season_year < y_)
                    for s_, y_ in min_year.items()
                )
            )
        )
    )
    for chunk in _batches(live_payload):
        await session.execute(insert(UserCategoryTaste).values(chunk))
    for chunk in _batches(frozen_payload):
        await session.execute(pg_insert(UserCategoryTaste).values(chunk).on_conflict_do_nothing())
    return len(live_payload) + len(frozen_payload)


# ── Подложка живого профиля (план ленты 25.09, Ф2; services/feed_profile) ───────────────────

_ALL_LANES = (TasteLane.ADULT, TasteLane.KIDS_DAROM, TasteLane.KIDS_SHOP)
# Популяционная норма dwell — по последнему месяцу: старше позиции и так обнулены, а привычки
# листания меняются с версиями приложения.
_POP_DWELL_DAYS = 30


#: Строки журнала Shop, которые не решения по показу: снятие сердца и крестика, запрос поиска.
_NOT_DECISIONS = (
    ShopInteractionOutcome.UNHEART,
    ShopInteractionOutcome.UNSKIP,
    ShopInteractionOutcome.SEARCH,
)


def _shop_epoch(si: type[ShopInteraction], settings: Settings) -> ColumnElement[bool]:
    """Нормы Shop — по текущей эпохе интерфейса (5.1 п. 10, `feed_profile.in_epoch`)."""
    if feed_profile.shop_vertical_epoch(settings):
        return si.ui == "vertical"
    return si.ui.is_distinct_from("vertical")


async def compute_profile_pop(
    session: AsyncSession, redis: Redis | None, settings: Settings, *, as_of: datetime
) -> feed_profile.PopStats:
    """Нормы прогона: r_pop по (источник, линия) — доля позитивных решений журнала за окно;
    лог-медиана и лог-p75 dwell по линии за месяц (клип сверху, как у личной нормы); COEC-кривая
    из Valkey (её считает недельный `recompute_coec_baseline`). Нормы — приоры: у человека с
    историей их перевешивает своё."""
    lo = as_of - timedelta(days=settings.interaction_retention_days)
    ii, si = ItemInteraction, ShopInteraction
    darom_lane = case((ii.group_key == "KIDS", TasteLane.KIDS_DAROM.value), else_="ADULT")
    rates: dict[str, float] = {}
    darom = (
        await session.execute(
            select(
                darom_lane,
                func.count().filter(ii.outcome == InteractionOutcome.FAVORITE),
                func.count().filter(ii.outcome != InteractionOutcome.UNFAVORITE),
            )
            .where(ii.created_at > lo, ii.created_at <= as_of)
            .group_by(darom_lane)
        )
    ).all()
    for lane, pos, total in darom:
        if total:
            rates[f"{feed_profile.SRC_DAROM}:{lane}"] = pos / total
    shop = (
        await session.execute(
            select(
                si.lane,
                func.count().filter(
                    si.outcome.in_([ShopInteractionOutcome.HEART, ShopInteractionOutcome.WARDROBE])
                ),
                func.count().filter(si.outcome.not_in(_NOT_DECISIONS)),
            )
            .where(si.created_at > lo, si.created_at <= as_of, _shop_epoch(si, settings))
            .group_by(si.lane)
        )
    ).all()
    for lane, pos, total in shop:
        if total:
            rates[f"{feed_profile.SRC_SHOP}:{lane}"] = pos / total

    clip = settings.attention_dwell_clip_ms
    dwell_lo = as_of - timedelta(days=_POP_DWELL_DAYS)
    dwell: dict[str, tuple[float, float]] = {}

    def _ln(col: Any) -> Any:
        return func.ln(func.least(func.greatest(col, 1), clip))

    for lane_expr, table, dwell_col, created, extra in (
        (
            darom_lane,
            ii,
            ii.dwell_ms,
            ii.created_at,
            ii.outcome != InteractionOutcome.UNFAVORITE,
        ),
        (
            si.lane,
            si,
            si.dwell_ms,
            si.created_at,
            and_(si.outcome.not_in(_NOT_DECISIONS), _shop_epoch(si, settings)),
        ),
    ):
        rows = (
            await session.execute(
                select(
                    lane_expr,
                    func.percentile_cont(0.5).within_group(_ln(dwell_col)),
                    func.percentile_cont(0.75).within_group(_ln(dwell_col)),
                )
                .select_from(table)
                .where(dwell_col.is_not(None), created > dwell_lo, created <= as_of, extra)
                .group_by(lane_expr)
            )
        ).all()
        for lane, med, p75 in rows:
            if med is not None and p75 is not None:
                dwell[str(lane)] = (float(med), float(p75))

    coec: dict[str, tuple[float, float]] = {}
    if redis is not None:
        try:
            raw = await redis.hgetall(feed_profile.COEC_BASELINE_KEY)  # type: ignore[misc]
            coec = dict(feed_profile.parse_pop({}, raw or {}).coec)
        except Exception:  # noqa: BLE001 — без COEC ожидание просто без поправки на усталость
            _log.warning("feed-signals: COEC read failed, profile run without fatigue correction")
    return feed_profile.PopStats(rates=rates, dwell=dwell, coec=coec, run=as_of.isoformat())


async def _prev_watermark(redis: Redis | None) -> datetime | None:
    """Водяной знак прошлого ЗАВЕРШЁННОГО прогона (публикуется в конце джобы). Упавший посреди
    прогон знак не сдвигает — следующая ночь пересчитает с прежнего."""
    if redis is None:
        return None
    try:
        raw = await redis.hget(feed_profile.POP_KEY, "run")  # type: ignore[misc]
        return datetime.fromisoformat(str(raw)) if raw else None
    except Exception:  # noqa: BLE001 — не знаем, где остановились: полный пересчёт
        return None


async def recompute_feature_taste(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis | None,
    *,
    settings: Settings,
    now: datetime | None = None,
    full: bool | None = None,
) -> int:
    """Ночная подложка `user_feature_taste` (Ф2). Возвращает число записанных строк.

    - Водяной знак `as_of` = старт − `profile_watermark_lag_sec`: ночь читает `created_at ≤ as_of`,
      живая свёртка — `> as_of`, двойного счёта и потерь нет;
    - инкрементально — только люди с событиями после знака прошлого прогона; полный пересчёт —
      в `profile_full_recompute_weekday`, при первом прогоне и если знак потерян (от дрейфа окна
      90 дней: у молчащего человека старые решения иначе не выпадали бы из подложки);
    - первым шагом снос вне охвата (`_opted_users_subq`: удалённые аккаунты);
    - батчи по `profile_batch_users` людей, каждый своей транзакцией, INSERT пачками по ширине
      строки (`_batches`, урок M16);
    - нормы прогона (r_pop, dwell, id прогона) публикуются в Valkey В КОНЦЕ: id прогона — ключ
      кэша подложки в процессах API, опубликованный раньше строк он закэшировал бы старые."""
    start = now or datetime.now(UTC)
    as_of = start - timedelta(seconds=settings.profile_watermark_lag_sec)
    lo = as_of - timedelta(days=settings.interaction_retention_days)
    prev = await _prev_watermark(redis)
    async with sm() as session, session.begin():
        await session.execute(
            delete(UserFeatureTaste).where(UserFeatureTaste.user_id.not_in(_opted_users_subq()))
        )
        if not settings.feed_kids_profile:
            # Флаг Kids (Ф6) выключен — производных данных о ребёнке (пол, размер) быть не должно:
            # снимаем и записанное, пока флаг был включён, а не ждём недельного полного пересчёта
            # (инкрементальный трогает только людей с новыми событиями; security-гейт D, M-3).
            await session.execute(
                delete(UserFeatureTaste).where(UserFeatureTaste.feature.like("kid\\_%"))
            )
        pop = await compute_profile_pop(session, redis, settings, as_of=as_of)
        if full is None:
            full = (
                prev is None
                or prev >= as_of
                or start.weekday() == (settings.profile_full_recompute_weekday)
            )
        since = lo if full or prev is None else max(prev, lo)
        ev = feed_profile.events_stmt(uids=None, lanes=_ALL_LANES, lo=since, hi=as_of).subquery()
        uids = set(
            (
                await session.scalars(
                    select(ev.c.uid).where(ev.c.uid.in_(_opted_users_subq())).distinct()
                )
            ).all()
        )
        if full:
            uids |= set((await session.scalars(select(UserFeatureTaste.user_id).distinct())).all())
    written = 0
    ordered = sorted(int(u) for u in uids)
    # Людей в батче не больше, чем влезает в лимит параметров asyncpg: id батча уходят в IN
    # каждой из семи частей UNION (урок M16), 7 × 4000 < 32 767.
    step = min(settings.profile_batch_users, _PG_MAX_PARAMS // 8)
    for i in range(0, len(ordered), step):
        chunk = ordered[i : i + step]
        async with sm() as session, session.begin():
            events = await feed_profile.load_events(
                session,
                feed_profile.events_stmt(uids=chunk, lanes=_ALL_LANES, lo=lo, hi=as_of),
            )
            # Ф4: атрибуты вещей пар — ночь учит их так же, как живая свёртка.
            events = await feed_profile.attach_attrs(session, events, settings)
            by_user: dict[int, list[feed_profile.Ev]] = {}
            for e in events:
                by_user.setdefault(e.uid, []).append(e)
            payload: list[dict[str, Any]] = []
            for uid in chunk:
                lanes = feed_profile.build_baseline(
                    by_user.get(uid, []), as_of=as_of, s=settings, pop=pop
                )
                payload.extend(feed_profile.baseline_rows(uid, lanes, as_of=as_of))
            await session.execute(
                delete(UserFeatureTaste).where(UserFeatureTaste.user_id.in_(chunk))
            )
            for part in _batches(payload):
                await session.execute(insert(UserFeatureTaste).values(part))
            written += len(payload)
    if redis is not None:
        try:
            pipe = redis.pipeline(transaction=True)
            pipe.delete(feed_profile.POP_KEY)
            pipe.hset(feed_profile.POP_KEY, mapping=feed_profile.pop_to_mapping(pop))
            await pipe.execute()
        except Exception:  # noqa: BLE001 — живой профиль возьмёт дефолтные нормы
            _log.warning("feed-signals: profile pop publish failed")
    _log.info(
        "feed-signals: feature taste %s, users=%d, rows=%d",
        "full" if full else "incremental",
        len(ordered),
        written,
    )
    return written


# ── Ретеншн (§3.3 + §12.1 legal) ────────────────────────────────────────────────────────────

# M16: просрочка ретеншна пишется в лог, если самая старая строка к чистке пережила срок больше
# чем на сутки-двое (обычный хвост между ночными прогонами). Это и есть факт для записи в
# DECISIONS (D-152): после выката первая же ночь вычистит просроченное, других следов не будет.
_OVERDUE_LOG_DAYS = 2


async def _log_overdue(
    sm: async_sessionmaker[AsyncSession],
    what: str,
    *,
    days: int,
    cutoff: datetime,
    where: list[ColumnElement[bool]],
) -> None:
    async with sm() as session:
        oldest = await session.scalar(
            select(func.min(ItemInteraction.created_at)).where(
                ItemInteraction.created_at < cutoff, *where
            )
        )
    if oldest is None:
        return
    overdue = (cutoff - _utc(oldest)).total_seconds() / 86_400.0
    if overdue >= _OVERDUE_LOG_DAYS:
        _log.warning(
            "feed-signals: %s хранились дольше %d дней: самая старая строка от %s, "
            "просрочка %.1f дн. (M16, вписать в D-152)",
            what,
            days,
            _utc(oldest).isoformat(),
            overdue,
        )


async def null_stale_positions(
    sm: async_sessionmaker[AsyncSession], *, days: int, batch: int
) -> int:
    """§12.1 legal: position/session_seq + deck-пара explore/deck_position NULL-яются через 14
    дней — позиционные данные исчерпывают цель раньше строки. Батчами (.limit() в цикле, образец
    purge_chats): таблица — будущая крупнейшая, одиночный UPDATE держал бы локи минутами."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    # Волна C: плюс серверный лог выдачи (page_seq, пропенсити, вариант, …) — один список
    # `POSITION_COLUMNS` на модели, чтобы новая колонка не пережила 14 дней молча.
    has_position = or_(
        *(getattr(ItemInteraction, col).is_not(None) for col in ITEM_POSITION_COLUMNS)
    )
    await _log_overdue(sm, "позиции", days=days, cutoff=cutoff, where=[has_position])
    total = 0
    for _ in range(_MAX_BATCHES):
        async with sm() as session, session.begin():
            ids = (
                await session.scalars(
                    select(ItemInteraction.id)
                    .where(ItemInteraction.created_at < cutoff, has_position)
                    .limit(batch)
                )
            ).all()
            if ids:
                await session.execute(
                    update(ItemInteraction)
                    .where(ItemInteraction.id.in_(ids))
                    .values(dict.fromkeys(ITEM_POSITION_COLUMNS))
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
    await _log_overdue(sm, "сырьё item_interactions", days=days, cutoff=cutoff, where=[])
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

    Флаг останавливает только ПЕРЕСЧЁТ. Ретеншн (обнуление позиций через 14 дней, чистка сырья
    через 90) идёт при любом значении флага (ревью 25.09, L30/M16): это удаление ПД в сроки,
    одобренные legal, и выключенный или забытый у воркера флаг не повод держать сырьё дольше.
    До 25.09 ретеншн стоял за гейтом, и воркер без `FEED_SIGNALS_ENABLED` не чистил ничего, пока
    backend с включённым флагом писал сырьё.

    M16 (план ленты 25.09): ретеншн — в `finally`. Раньше он шёл ПОСЛЕ пересчёта той же джобы, и
    упавший апсерт (2048+ срезов, лимит параметров asyncpg) молча отменял и 14-дневное обнуление
    позиций, и 90-дневную чистку сырья — сроки, одобренные legal (§12.7). Теперь исключение
    пересчёта всё равно поднимается (джоба красная в логах), но ретеншн к этому моменту отработал.

    L30: Coolify настраивает переменные у backend и worker РАЗДЕЛЬНО. Если в процессе воркера
    `FEED_SIGNALS_ENABLED` не задан вовсе, флаг молча равен дефолту False, и ночной вкус не
    строится, хотя сбор сырья в backend включён. Такой случай пишется в лог громко.
    """
    _ = ctx
    settings = get_settings()
    if "feed_signals_enabled" not in settings.model_fields_set:
        _log.error(
            "feed-signals: FEED_SIGNALS_ENABLED не задан в окружении ВОРКЕРА (дефолт %s) — "
            "ночной вкус не строится (ретеншн item_interactions идёт). "
            "Сверить переменную у ресурса worker в Coolify (L30).",
            settings.feed_signals_enabled,
        )
    upserted = nulled = purged = profile_rows = 0
    try:
        if settings.feed_signals_enabled:
            async with SessionFactory() as session, session.begin():
                upserted = await recompute_taste(session, settings=settings)
            # Волна C (Ф2): подложка живого профиля — своими транзакциями по батчам, после
            # legacy-агрегатов (их Shop читает до Ф2b). Упала — ретеншн ниже всё равно идёт.
            profile_rows = await recompute_feature_taste(SessionFactory, redis, settings=settings)
    finally:
        try:
            nulled = await null_stale_positions(
                SessionFactory,
                days=settings.interaction_position_ttl_days,
                batch=settings.retention_batch_size,
            )
        finally:
            purged = await purge_item_interactions(
                SessionFactory,
                days=settings.interaction_retention_days,
                batch=settings.retention_batch_size,
            )
            _log.info(
                "feed-signals: retention done, positions_nulled=%d, interactions_purged=%d",
                nulled,
                purged,
            )
    return {
        "taste_upserted": upserted,
        "profile_rows": profile_rows,
        "positions_nulled": nulled,
        "interactions_purged": purged,
    }


# ── COEC-baseline (§12.1) ───────────────────────────────────────────────────────────────────


async def compute_coec_baseline(session: AsyncSession, r: Redis) -> dict[str, int]:
    """Кривая усталости: доля сердец на показ по бакетам глубины сессии (COEC, §12.1).

    SWAP 2.0, волна 2 (`04-feed-vertical-signals.md` §3 п. 12): считается по ленте магазинов, а
    не по Даром (он закрывается), и **только по ε-показам** — случайные карточки не зависят от
    ранжирования, поэтому их кривая и есть усталость, а не качество выдачи. Показ — строка
    решения или просмотр без решения (`shop_views`: пролёты, повторные проходы). Только
    вертикальная лента, вход «лента» (не поиск, не «Похожие», не «Не хватает»), без скипов под
    фильтром. Порог `COEC_MIN_N` на бакет: ниже — прежнее значение остаётся, ключ не стирается
    (до набора данных — значения колоды как стартовые).

    Security 20.10 (M-1): кривая общая для всех, поэтому один аккаунт не должен её двигать.
    Решения — только по карточкам из лога выдачи (`page_seq` есть: ε знает сервер, а не метка
    клиента); пара (человек, товар) — один показ, решение важнее просмотра, сердце важнее скипа;
    вклад человека в бакет — не больше `COEC_USER_BUCKET_CAP`."""
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(days=settings.coec_baseline_window_days)
    si = ShopInteraction
    decisions = (
        await session.execute(
            select(si.user_id, si.product_id, si.session_seq, si.outcome).where(
                si.session_seq.is_not(None),
                si.page_seq.is_not(None),
                si.created_at >= cutoff,
                si.explore.is_(True),
                si.ui == "vertical",
                si.source == "feed",
                si.filtered.is_not(True),
                si.outcome.in_(
                    [
                        ShopInteractionOutcome.HEART,
                        ShopInteractionOutcome.SKIP,
                        ShopInteractionOutcome.WARDROBE,
                    ]
                ),
            )
        )
    ).all()
    views = (
        await session.execute(
            select(ShopView.user_id, ShopView.product_id, ShopView.session_seq).where(
                ShopView.session_seq.is_not(None),
                ShopView.created_at >= cutoff,
                ShopView.explore.is_(True),
                ShopView.ui == "vertical",
                ShopView.source == "feed",
            )
        )
    ).all()
    # Пара (человек, товар) → (глубина показа, сердце). Сердце перекрывает скип той же пары,
    # просмотр без решения пару не перекрывает.
    shows: dict[tuple[int, int], tuple[int, bool]] = {}
    for uid, pid, seq, outcome in decisions:
        heart = outcome == ShopInteractionOutcome.HEART
        prev = shows.get((uid, pid))
        if prev is None or (heart and not prev[1]):
            shows[(uid, pid)] = (seq, heart)
    for uid, pid, seq in views:
        shows.setdefault((uid, pid), (seq, False))

    counts: dict[str, list[int]] = {name: [0, 0] for name, _lo, _hi in _COEC_BUCKETS}  # [fav, n]
    per_user: dict[tuple[int, str], int] = {}
    for (uid, _pid), (seq, hearted) in shows.items():
        for name, lo, hi in _COEC_BUCKETS:
            if seq >= lo and (hi is None or seq <= hi):
                if per_user.get((uid, name), 0) >= COEC_USER_BUCKET_CAP:
                    break
                per_user[(uid, name)] = per_user.get((uid, name), 0) + 1
                counts[name][1] += 1
                if hearted:
                    counts[name][0] += 1
                break
    mapping: dict[str, str] = {}
    written = 0
    for name, (fav, n) in counts.items():
        if n >= COEC_MIN_N:
            mapping[f"n:{name}"] = str(n)
            mapping[f"rate:{name}"] = f"{(fav / n):.6f}"
            written += 1
    if mapping:
        mapping["computed_at"] = datetime.now(UTC).isoformat()
        pipe = r.pipeline(transaction=False)
        pipe.hset(COEC_BASELINE_KEY, mapping=mapping)
        if "n:31_60" in mapping or "n:61_plus" in mapping:
            pipe.hdel(COEC_BASELINE_KEY, "n:31_plus", "rate:31_plus")  # хвост колоды
        await pipe.execute()
    return {"coec_rows": len(decisions) + len(views), "coec_buckets": written}


async def recompute_coec_baseline(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Недельный крон (ctx unused)."""
    _ = ctx
    async with SessionFactory() as session:
        return await compute_coec_baseline(session, redis)
