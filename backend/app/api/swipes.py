"""Swipe endpoints (D-18 pivot). Right «в избранное» → Favorite (zero-cost, no hold,
no rate-limit); left «мимо» → permanent skip; «Пропущенные» recovery un-skips (D-31).
Thin router; logic in favorite_service / swipe_service. The points brake moved to «Хочу
забрать» (POST /items/{id}/request)."""

from __future__ import annotations

import contextlib
import logging

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, RedisDep, SessionDep, StorageDep
from app.core import ratelimit
from app.core.config import get_settings
from app.models.enums import InteractionOutcome
from app.schemas.item import MissedItemRead
from app.schemas.swipe import SwipeLeftIn, SwipeRightIn
from app.services import favorite_service, feed_deck, feed_signal_service, swipe_service

router = APIRouter(prefix="/swipes", tags=["swipes"])
_settings = get_settings()
_log = logging.getLogger(__name__)


async def _enforce_signal_limit(redis: RedisDep, user_id: int) -> None:
    """feed-signals §4.4: анти-DoS-потолок свайпов (его раньше не было — D-18 zero-cost).
    Best-effort по Valkey: 429 честно долетает, а вот упавший Valkey свайп НЕ роняет (свайп жил
    без Valkey всегда, контракт impressions) — иначе хиккап брокера гасил бы ядро продукта.

    За мастер-флагом (ревью 2026-08-28): §4.4 выводит потолок из write-amplification довеска, а
    при feed_signals_enabled=False record_swipe — no-op и амплификации нет. Без гейта лимитер
    был бы единственным always-on поведенческим изменением свайпов — и старый APK (без ветки
    429) ловил бы «Нет связи» на живой сети ещё ДО всякого включения сбора."""
    if not _settings.feed_signals_enabled:
        return
    try:
        await ratelimit.enforce_swipe_signal(redis, _settings, user_id=user_id)
    except ratelimit.RateLimited:
        raise
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации свайпа
        _log.warning("swipe signal rate-limit skipped: Valkey unavailable")


@router.post("/right", status_code=204, response_class=Response)
async def swipe_right(
    body: SwipeRightIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Right-swipe «в избранное» (D-18): add to favorites. No hold, item stays in the feed.
    Сигнальный довесок тела (dwell/zoom/позиции) — опционален и пишется В ТОЙ ЖЕ транзакции,
    что Favorite (feed-signals §4.3); за флагом feed_signals_enabled."""
    await _enforce_signal_limit(redis, user.id)
    res = await favorite_service.add_favorite(session, user_id=user.id, item_id=body.item_id)
    if res.inserted and _settings.feed_sess_enabled:
        # feed-signals §12.4 (за флагом, дефолт OFF): favorite +2 → эфемерный буст группы.
        # Только на реальную вставку — идемпотентный повтор не новое намерение.
        await feed_deck.session_bump_for_item(
            session,
            redis,
            _settings,
            user_id=user.id,
            item_id=body.item_id,
            delta=feed_deck.SESS_FAVORITE_DELTA,
        )
    await feed_signal_service.record_swipe(
        session,
        redis,
        user=user,
        item=res.item,
        inserted=res.inserted,
        outcome=InteractionOutcome.FAVORITE,
        body=body,
    )
    await session.commit()
    if res.inserted:
        # M2 (аудит ленты 2026-09-25): лайк сбрасывает кэш аффинности ПОСЛЕ коммита — иначе
        # пересчёт мог бы успеть до строки Favorite и закэшировать профиль без неё.
        await feed_deck.invalidate_affinity(redis, user.id)
    return Response(status_code=204)


@router.post("/left", status_code=204, response_class=Response)
async def swipe_left(
    body: SwipeLeftIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    await _enforce_signal_limit(redis, user.id)
    item, inserted = await swipe_service.skip(session, user_id=user.id, item_id=body.item_id)
    if (
        inserted
        and _settings.feed_sess_enabled
        and body.dwell_ms is not None
        and body.dwell_ms < feed_deck.SESS_FAST_LEFT_MS
    ):
        # feed-signals §12.4: быстрый left (<1.2с) −1 — единственное событие буста, чью
        # классификацию задаёт dwell (так §12.4 определяет само событие); в hash телеметрия
        # не попадает — только group_key → счёт (файрвол §12.4).
        await feed_deck.session_bump_for_item(
            session,
            redis,
            _settings,
            user_id=user.id,
            item_id=body.item_id,
            delta=feed_deck.SESS_FAST_LEFT_DELTA,
        )
    await feed_signal_service.record_swipe(
        session,
        redis,
        user=user,
        item=item,
        inserted=inserted,
        outcome=InteractionOutcome.SKIP,
        body=body,
    )
    await session.commit()
    return Response(status_code=204)


@router.get("/missed", response_model=list[MissedItemRead])
async def missed(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[MissedItemRead]:
    """«Пропущенные» (D-31): recent left-swipes on still-ACTIVE items, newest first."""
    rows = await swipe_service.list_missed(
        session,
        user_id=user.id,
        within_hours=_settings.swipe_missed_window_hours,
        limit=_settings.swipe_missed_max,
    )
    return [
        MissedItemRead(
            id=item.id,
            title=item.title,
            photos=[storage.url(item.photos[0])] if item.photos else [],
            price_points=item.price_points or 0,
            condition=item.condition,
            size=item.size,  # D-52
            distance_bucket="neighbor",
            category_name=category_name,
            swiped_left_at=swiped_left_at,
        )
        for item, category_name, swiped_left_at in rows
    ]


@router.post("/missed/{item_id}/reclaim", status_code=204, response_class=Response)
async def reclaim(
    item_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Un-skip a recent left-swipe → the item returns to the feed (D-31). No points cost."""
    await swipe_service.reclaim(
        session,
        user_id=user.id,
        item_id=item_id,
        within_hours=_settings.swipe_missed_window_hours,
    )
    await session.commit()
    # Bug #4 (QS-H2): вещь могла попасть в деку explore-картой — тогда она сидит в per-user
    # shown-set и исключается из КАЖДОГО feed-запроса до конца TTL (~1ч), даже после reclaim.
    # Явный SREM: повторный показ после «вернуть» — желаемое поведение, не дубль. Best-effort:
    # Valkey-хиккап не должен ронять уже закоммиченный reclaim (204 в любом случае).
    with contextlib.suppress(Exception):
        await redis.srem(swipe_service.explore_shown_key(user.id), str(item_id))  # type: ignore[misc]
    return Response(status_code=204)
