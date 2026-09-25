"""feed_signal_service — сбор поведенческих сигналов деки (docs/architecture/feed-signals.md).

Один вызов свайпа → два независимых приёмника (§0 п.2, §3):
- труба A: анонимный Valkey-агрегат внимания на вещи (dwell/zoom, паттерн `impressions`) —
  качество карточки; identity нет по конструкции;
- труба C: пер-юзерная строка `item_interactions` — сырьё вкусового профиля; пишется ВСЕМ
  (D-127, owner 2026-08-28: основание договорное — персонализация объявлена функцией сервиса в
  обязательной политике; прежний opt-in Цели 11 снят).
Ни один не читает другой; источник один. Труба B (D-60 analytics) не трогается вовсе — guard
не дырявим исключениями (§3).

Всё за мастер-флагом `feed_signals_enabled` (§6, дефолт False): выключен → поля принимаются и
молча игнорируются — legal-чеклист блокирует первый прод-сбор, не код.

Запись строки — В ТОЙ ЖЕ транзакции, что существующий свайп (§4.3): никакой отдельной
коммит-точки. Valkey-шаги — best-effort (try/except): Valkey лёг — свайп прошёл (контракт
`impressions`).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import InteractionOutcome, ItemStatus, TasteLane
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.schemas.swipe import SwipeSignalIn
from app.services import feed_deck, feed_log
from app.services.item_features import color_family_of

_log = logging.getLogger(__name__)

# Труба A: Valkey-хэши item_id → накопленное значение; 5-мин ARQ-flush в колонки Item
# (RENAME-swap, паттерн feed_ranking.IMPRESSIONS_*). Значения — float: вклад молодого И
# непроверенного аккаунта демпфируется дробным множителем (§4.5), HINCRBYFLOAT.
DWELL_SUM_PENDING = "feed:signals:dwell_ms:pending"
DWELL_SUM_FLUSHING = "feed:signals:dwell_ms:flushing"
DWELL_N_PENDING = "feed:signals:dwell_n:pending"
DWELL_N_FLUSHING = "feed:signals:dwell_n:flushing"
ZOOM_PENDING = "feed:signals:zoom:pending"
ZOOM_FLUSHING = "feed:signals:zoom:flushing"

# §3.1: идемпотентность HTTP-ретраев — SET NX EX 48h. Пространство ключей НАМЕРЕННО отдельное
# от `analytics:dedup:*` (D-60): у обезличенного канала своя линия защиты, смешивать нельзя.
_DEDUP_TTL_SEC = 48 * 3600


def _dedup_key(user_id: int, interaction_id: str) -> str:
    return f"feed:sig:dedup:{user_id}:{interaction_id}"


async def _young_unproven(session: AsyncSession, user: User) -> bool:
    """§4.5: тот же ПРЕДИКАТ, что у `_HEAL_FAVORITE_SQL` (workers/feed_ranking.py), не сам
    стейтмент — он жёстко привязан к `UPDATE items ... FROM favorites`. Молодой (моложе
    feed_heal_young_hours) И непроверенный (ни одной сделки, дошедшей до accepted_at) аккаунт —
    кандидат на фейк-ферму, его вклад в item-агрегат демпфируется."""
    s = get_settings()
    cutoff = datetime.now(UTC) - timedelta(hours=s.feed_heal_young_hours)
    created = user.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    if created <= cutoff:
        return False
    accepted = await session.scalar(
        select(Deal.id)
        .where(
            or_(Deal.giver_id == user.id, Deal.receiver_id == user.id),
            Deal.accepted_at.is_not(None),
        )
        .limit(1)
    )
    return accepted is None


async def _category_snapshot(session: AsyncSession, category_id: int) -> tuple[str, str]:
    """§3.1: category_key/group_key — снимок СТРОКОЙ на момент записи (атомики ретайрятся, D-71;
    исторический факт должен пережить ключ)."""
    row = (
        await session.execute(
            select(Category.key, Category.group_key).where(Category.id == category_id)
        )
    ).one()
    return row[0], row[1]


async def record_swipe(
    session: AsyncSession,
    redis: Redis,
    *,
    user: User,
    item: Item,
    inserted: bool,
    outcome: InteractionOutcome,
    body: SwipeSignalIn,
) -> None:
    """§4.3, в транзакции существующего свайпа: дедуп interaction_id → клэмп photo_views до
    len(item.photos) → INSERT item_interactions → best-effort HINCRBY Valkey.

    Никакого «если есть opt-in» тут НЕТ (гейт-прогон 2026-08-30 поправил формулировку): opt-in
    снят в D-127, единственный выключатель записи — мастер-флаг `feed_signals_enabled` ниже.
    Вызывается ДО commit роутера — строка едет тем же коммитом, что Favorite/SwipeLeft
    («показ = решение»: строка на успешный ack, §12.1)."""
    settings = get_settings()
    if not settings.feed_signals_enabled:
        return  # §6: сбор выключен — довесок принят и молча проигнорирован
    if not inserted:
        return  # идемпотентный повтор свайпа — не новое решение, показа не было
    if item.owner_id == user.id:
        # §4.5: свайп по своей вещи — обход фильтра ленты (тревога, не данные). Для right сюда
        # не дойти (add_favorite даёт 422), для left это единственный заслон.
        return
    if item.status is not ItemStatus.ACTIVE:
        # Ревью 2026-08-28, симметрия с visibility-гейтом right (add_favorite, IDOR-фикс):
        # left принимает ЛЮБОЙ существующий item_id (skip обязан работать), но лента не-ACTIVE
        # не отдаёт — dwell/zoom по невидимой вещи (PENDING/REJECTED/чужой район) это отравление
        # анонимного агрегата чужих вещей, не данные. Сам скип пишется как раньше (swipe_lefts),
        # телеметрия и труба A — нет.
        return
    if body.interaction_id is not None:
        try:
            fresh = await redis.set(
                _dedup_key(user.id, body.interaction_id), "1", ex=_DEDUP_TTL_SEC, nx=True
            )
            if not fresh:
                return  # ретрай уже записанного вызова
        except Exception:  # noqa: BLE001 — Valkey лёг: пишем без дедупа, дубль дешевле потери
            _log.warning("feed-signals: dedup check failed, writing without dedup")

    # §4.5: photo_views > len(photos) → клэмп до факта (схема зажала до 20, тут — до реальности).
    photo_views = body.photo_views
    if photo_views is not None:
        photo_views = min(photo_views, len(item.photos))

    # §3 труба C: сырьё вкуса — у ВСЕХ (D-127, owner 2026-08-28: основание договорное,
    # прежний opt-in Цели 11 снят; поле User.taste_profile_opt_in мертво до уборки).
    category_key, group_key = await _category_snapshot(session, item.category_id)
    lane = TasteLane.for_darom(group_key)
    # Колода по линии (волна C): детскую вещь ищем сначала в детской колоде, взрослую — во
    # взрослой; вторая — на случай детского под явным фильтром групп во взрослом режиме.
    deck_lanes = (
        (feed_deck.LANE_KIDS, feed_deck.LANE_DAROM)
        if lane is TasteLane.KIDS_DAROM
        else (feed_deck.LANE_DAROM, feed_deck.LANE_KIDS)
    )
    # План ленты 25.09 (Ф3): семья цвета снимком — решение принималось по этому цвету.
    color_family = await color_family_of(session, item.id)
    deck_position: int | None = None
    explore: bool | None = None
    if settings.feed_deck_enabled:
        # feed-deck-spec §12 пп.1-2: сервер проставляет позицию в колоде одним LPOS в момент
        # ack (вещь ещё в снапшоте) + принадлежность ε-набору (показ из пина исключается из
        # оценки сортировки и отдельно меряет ценность разведки). NULL в legacy и в shadow
        # (там юзер видел legacy-выдачу, deck-координата показа не соответствует).
        deck_position, explore = await feed_deck.swipe_deck_marks(
            redis, user_id=user.id, item_id=item.id, lanes=deck_lanes
        )
    # Серверный лог выдачи (Ф1, волна C): мета отданной страницы — номер страницы, пропенсити ε,
    # плечо холдаута, формула. Клиент ничего не шлёт. Карточки не из ленты (поиск, «Пропущенные»)
    # меты не имеют — поля NULL.
    meta = await feed_log.lookup_any(redis, user_id=user.id, streams=deck_lanes, item_id=item.id)
    session.add(
        ItemInteraction(
            user_id=user.id,
            item_id=item.id,
            category_key=category_key,
            group_key=group_key,
            outcome=outcome,
            dwell_ms=body.dwell_ms,
            photo_views=photo_views,
            zoomed=body.zoomed,
            info_opened=body.info_opened,
            position=body.position,
            session_seq=body.session_seq,
            explore=explore,
            deck_position=deck_position,
            lane=lane.value,
            page_seq=meta.page_seq if meta else None,
            # Пропенсити нужна только ε-показу (IPS); у ранжированной карточки её нет.
            explore_propensity=meta.explore_propensity if meta and explore else None,
            variant=meta.variant if meta else None,
            policy_version=meta.policy_version if meta else None,
            cold_start_variant=meta.cold_start_variant if meta else None,
            client_version=await feed_log.client_version(session, user.id),
            color_family=color_family,
        )
    )

    # Труба A: анонимный агрегат внимания — у всех, без identity. Best-effort: Valkey лёг —
    # свайп прошёл (контракт impressions, §4.3).
    if body.dwell_ms is not None or body.zoomed:
        try:
            damp = (
                get_settings().feed_favorite_young_damp
                if await _young_unproven(session, user)
                else 1.0
            )
            pipe = redis.pipeline(transaction=False)
            if body.dwell_ms is not None:
                pipe.hincrbyfloat(DWELL_SUM_PENDING, str(item.id), body.dwell_ms * damp)
                pipe.hincrbyfloat(DWELL_N_PENDING, str(item.id), damp)
            if body.zoomed:
                pipe.hincrbyfloat(ZOOM_PENDING, str(item.id), damp)
            await pipe.execute()
        except Exception:  # noqa: BLE001 — телеметрия не важнее бизнес-действия
            _log.warning("feed-signals: item-aggregate HINCRBY failed (item %s)", item.id)


async def record_unfavorite(session: AsyncSession, *, user: User, item_id: int) -> None:
    """§9 п.1 (owner 2026-08-28): DELETE /favorites/{id} → outcome=UNFAVORITE — след сожаления
    без нового UI (раньше строка favorites уничтожалась без следа). Вызывается ТОЛЬКО на
    реальное удаление (идемпотентный повтор DELETE следа не плодит), в той же транзакции.
    Телеметрии у жеста нет — пишется голый исход."""
    settings = get_settings()
    if not settings.feed_signals_enabled:
        return
    row = (
        await session.execute(
            select(Item.id, Item.owner_id, Item.category_id).where(Item.id == item_id)
        )
    ).one_or_none()
    if row is None or row.owner_id == user.id:
        return  # вещь уже удалена (снимать нечего) / собственная (§4.5)
    category_key, group_key = await _category_snapshot(session, row.category_id)
    session.add(
        ItemInteraction(
            user_id=user.id,
            item_id=item_id,
            category_key=category_key,
            group_key=group_key,
            outcome=InteractionOutcome.UNFAVORITE,
            lane=TasteLane.for_darom(group_key).value,
            color_family=await color_family_of(session, item_id),
        )
    )
