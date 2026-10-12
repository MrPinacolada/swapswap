"""favorite_service — the right-swipe «в избранное» (D-18). Zero-cost, NO points hold,
no transaction-atomicity needed (favorites carry no economic weight). The display
`state` («забрали не тобой» etc.) is derived at read time from item.status + the
user's own live Deal — never stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemSize, ItemStatus
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import analytics, item_service, wardrobe_service

_LIVE_DEAL = (
    DealStatus.REQUESTED,
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
)


@dataclass(frozen=True)
class FavoriteItemView:
    item_id: int
    owner_id: int  # for the geo obfuscation key (owner+location, not item — anti-triangulation)
    title: str
    photo_keys: list[str]
    price_points: int
    condition: ItemCondition | None
    size: ItemSize | None  # B-80 (D-52): в шторке избранного размера не было вовсе
    # B-84 (B-05): теги изъянов от нейромодерации + приписка о состоянии. Тот же класс пропуска,
    # что и `size`: в ленте показаны, в избранном не существовали, а заявка оформляется отсюда.
    defect_flags: list[str]
    condition_note: str | None
    category_name: str
    item_district: str | None
    # B-55: raw pin, kept in-process ONLY so the router can compute the obfuscated circle. Never
    # serialized (the router turns geo_pinned + lat/lon into approx_* and drops the truth).
    geo_pinned: bool
    lat: float | None
    lon: float | None
    state: str  # available | pending | reserved | gone | mine
    tryon_photo_ok: bool | None  # PM-gate 2026-07-15: «есть кадр, пригодный для примерки»
    group_key: str | None  # D-57: fit-гейт try-on в detail-шите
    # UX-gate (item 4): владелец для перехода в профиль отдающего из detail-шита. При public_hidden
    # роутер отдаёт owner_* = None (строки профиля нет — паритет с feed-карточкой #41).
    owner_name: str | None
    owner_avatar_key: str | None
    owner_public_hidden: bool
    owner_is_seed: bool  # D-86: сервисный профиль платформы
    # B-80: вещь уже снята в гардероб (D-66). Правда о состоянии кнопки «В гардероб» приезжает с
    # сервера — до этого она жила локальным стейтом шторки и умирала с её закрытием.
    in_wardrobe: bool
    # D-0.36: когда сохранили — ключ склейки с товарами в `GET /favorites/all` (один список по
    # времени сохранения, 08-ui-final §2.3 экран 17).
    saved_at: datetime


@dataclass(frozen=True)
class AddFavoriteResult:
    """Расширенный результат для сигнального слоя (feed-signals.md §4.3): роутеру свайпа нужны
    сам Item (снимок категории, len(photos)-клэмп) и факт РЕАЛЬНОЙ вставки (идемпотентный повтор
    — не новое решение, строка interactions на него не пишется)."""

    item: Item
    inserted: bool
    first_interest_owner_id: int | None  # §7 «присматривается»; None = не первый интерес


async def add_favorite(session: AsyncSession, *, user_id: int, item_id: int) -> AddFavoriteResult:
    """Add to favorites. Idempotent (unique user+item) — re-adding is a no-op. VISIBILITY-GATED
    (IDOR fix): only an item the user can ALREADY see may be favorited — ACTIVE (feed-public), their
    own, or one they're a live-deal party to (receiver re-favouriting after requesting). Otherwise
    sequential BigInteger ids could be enumerated to `POST /favorites/{id}` a stranger's PENDING/
    REJECTED/cross-city item and read its content + pickup circle via GET /favorites.

    §7 newcomer signal: `first_interest_owner_id` = the OWNER id when this is the item's FIRST sign
    of interest (a real insert while it had zero favorites AND zero requests) so the router can
    send the gentle «кто-то присматривается» — otherwise None. A request already fires
    deal:requested, so we only break the silence on the (previously unnotified) first favorite."""
    item = await session.get(Item, item_id)
    if item is None:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # Feed ranking: a self-favorite would inflate favorite_count → self-boost the score (BA gate).
    # Favoriting your own item was harmless when it was cosmetic; now it's blocked outright.
    if item.owner_id == user_id:
        raise AppError("self_favorite", "Нельзя добавить свою вещь в избранное.", 422)
    if item.status != ItemStatus.ACTIVE:
        party = await session.scalar(
            select(Deal.id).where(
                Deal.item_id == item_id,
                (Deal.receiver_id == user_id) | (Deal.giver_id == user_id),
                Deal.status.in_(_LIVE_DEAL),
            )
        )
        if party is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
    # Count only a REAL insert (returning None = idempotent re-add) so a double POST can't inflate.
    inserted = await session.scalar(
        pg_insert(Favorite)
        .values(user_id=user_id, item_id=item_id)
        .on_conflict_do_nothing(constraint="uq_favorite_user_item")
        .returning(Favorite.id)
    )
    # First interest iff a real insert AND the item had NO prior interest (item was loaded before
    # the insert, so its counters are pre-insert values). Drives the §7 «присматривается» signal.
    first_interest = inserted is not None and item.favorite_count == 0 and item.request_count == 0
    if inserted is not None:
        await session.execute(
            update(Item).where(Item.id == item_id).values(favorite_count=Item.favorite_count + 1)
        )
        # D-60: только реальная вставка — идемпотентный повтор не инфлирует конверсию feed→swipe
        # (счётчик favorite_count был защищён, событие — нет). D-183: с человеком.
        analytics.emit(session, "swipe_right", item_id=item_id, actor=user_id)
    return AddFavoriteResult(
        item=item,
        inserted=inserted is not None,
        first_interest_owner_id=item.owner_id if first_interest else None,
    )


async def mark_hint_seen(session: AsyncSession, *, user_id: int) -> None:
    """Баннер «сердечко ≠ заявка» показан (gates 2026-08-12). Ставится в момент ПОКАЗА, а не
    закрытия — убитое на баннере приложение не должно перезапускать обучение. Идемпотентно
    (WHERE IS NULL); аналитика пишется только на реальный флип, чтобы ретраи клиента не
    инфлировали показы."""
    flipped = await session.scalar(
        update(User)
        .where(User.id == user_id, User.favorite_hint_seen_at.is_(None))
        .values(favorite_hint_seen_at=func.now())
        .returning(User.id)
    )
    if flipped is not None:
        analytics.emit(session, "favorite_hint_shown")


async def remove_favorite(session: AsyncSession, *, user_id: int, item_id: int) -> bool:
    """Remove a favorite. Idempotent (no error if absent). Decrement the count only if a row was
    actually removed (floored at 0). Returns whether a row WAS removed — сигнальному слою
    (outcome=UNFAVORITE, feed-signals §9 п.1) след пишется только на реальное снятие."""
    deleted = await session.scalar(
        delete(Favorite)
        .where(Favorite.user_id == user_id, Favorite.item_id == item_id)
        .returning(Favorite.id)
    )
    if deleted is not None:
        await session.execute(
            update(Item)
            .where(Item.id == item_id)
            .values(favorite_count=func.greatest(Item.favorite_count - 1, 0))
        )
    return deleted is not None


async def list_favorites(session: AsyncSession, *, user_id: int) -> list[FavoriteItemView]:
    """My favorites with the derived display `state`. `mine` = I have a live deal on it."""
    my_live = set(
        await session.scalars(
            select(Deal.item_id).where(Deal.receiver_id == user_id, Deal.status.in_(_LIVE_DEAL))
        )
    )
    rows = (
        await session.execute(
            select(
                Item,
                Category.name,
                Category.group_key,
                User.name,
                User.avatar_url,
                User.public_hidden,
                User.is_seed,
                User.deleted_at,
                Favorite.created_at,
            )
            .join(Favorite, Favorite.item_id == Item.id)
            .join(Category, Category.id == Item.category_id)
            .join(User, User.id == Item.owner_id)
            .where(Favorite.user_id == user_id)
            .order_by(Favorite.id.desc())
        )
    ).all()
    # B-80: «уже в гардеробе» — ОДНИМ запросом на страницу, до цикла. Пер-элементный подзапрос дал
    # бы N обращений на список, который человек открывает целиком. Мастер-флаг гардероба выключен
    # → запрос не делаем вовсе: роутер `/wardrobe` в этом режиме отвечает 404, кнопки на клиенте
    # нет, и ответ заведомо пуст.
    in_wardrobe: set[int] = set()
    if rows and get_settings().wardrobe_enabled:
        in_wardrobe = await wardrobe_service.feed_items_in_wardrobe(
            session, user_id=user_id, item_ids=[row[0].id for row in rows]
        )
    views: list[FavoriteItemView] = []
    for row in rows:
        item, category_name, group_key = row[0], row[1], row[2]
        owner_name, owner_avatar_key, owner_hidden, owner_seed = row[3], row[4], row[5], row[6]
        owner_gone = row[7] is not None
        if item.id in my_live:
            state = "mine"
        elif owner_gone:
            # B-85 (гейт-прогон 2026-08-30): джойн на `User` тут был, а `deleted_at` не читался —
            # и вещь ушедшей хозяйки висела в избранном как `available`, с кнопкой «Хочу забрать».
            # Забрать её нельзя в принципе: хозяйка больше не войдёт (403 в `deps`), принять
            # заявку некому, заявитель досидел бы до T1c-таймаута, всё это время держа резерв цены
            # (D-97). Лента такие вещи фильтрует с B-85, а этот список — нет: сюда они попали
            # раньше, чем хозяйка ушла.
            #
            # `gone`, а НЕ «убрать строку»: карточку сохранил человек, и молча испарившееся
            # избранное читается как баг приложения. Тот же исход, к которому привёл бы штатный
            # путь: `delete_account` закрывает открытые вещи в REJECTED → `gone`. Мимо него
            # проходят бэклог до 2026-07-13 и гонка публикации в окне удаления.
            state = "gone"
        elif item.status == ItemStatus.ACTIVE:
            state = "available"
        elif item.status == ItemStatus.PENDING_ACCEPTANCE:
            state = "pending"
        elif item.status == ItemStatus.RESERVED:
            state = "reserved"
        elif item.status in (ItemStatus.PENDING, ItemStatus.NEEDS_REVIEW):
            # Вещь на (пере)проверке — она НЕ ушла. Раньше проваливалась в `gone`, и человеку,
            # который её сохранил, показывали «Отдано» и «0 баллов»: хозяйка поправила фото, а
            # трое сохранивших вычеркнули вещь. Спрос, накопленный за сутки, стирался одной
            # переотправкой (owner 2026-08-03).
            state = "paused"
        else:  # HANDED_OVER / REJECTED
            state = "gone"
        views.append(
            FavoriteItemView(
                item_id=item.id,
                owner_id=item.owner_id,
                title=item.title,
                photo_keys=list(item.photos),
                price_points=item.price_points or 0,
                condition=item.condition,
                size=item.size,
                # B-84: в БД колонка nullable (NULL = «модерация тегов не ставила»), наружу —
                # всегда список, как в `FeedItemRead`: клиенту хватает «пусто/непусто».
                defect_flags=list(item.defect_flags or []),
                condition_note=item.condition_note,
                category_name=category_name,
                item_district=item.district,
                geo_pinned=item.geo_pinned,
                lat=item.lat,
                lon=item.lon,
                state=state,
                tryon_photo_ok=item_service.tryon_photo_ok(item),
                group_key=group_key or None,
                owner_name=owner_name,
                owner_avatar_key=owner_avatar_key,
                owner_public_hidden=owner_hidden,
                owner_is_seed=owner_seed,
                in_wardrobe=item.id in in_wardrobe,
                saved_at=row[8],
            )
        )
    return views
