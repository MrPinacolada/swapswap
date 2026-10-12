"""onboarding_service — серверная часть онбординга v2 (08-ui-final §1.6, D-0.29 / D-0.30),
разовые подсказки Shop и серверная позиция ленты.

Версия онбординга, которую человек прошёл, живёт в `users.onboarding_version` (0 = старый,
2 = единый обязательный проход с магазинами). Что показывать — считает сервер в `GET /users/me`:

- `onboarding_required` = version < 2 И `shop_feed_enabled`. Пока Shop выключен, новый онбординг
  не показывается никому: слайды про магазины без магазинов — ложь.
- `onboarding_existing` = аккаунт старше `EXISTING_AFTER` в момент чтения профиля. Критерий
  возраста, а не «есть хоть одна вещь/сделка/баллы кроме бонуса»: одно сравнение без запросов,
  и «существующий» здесь значит «пользовался до переворота», а не «успел что-то сделать». Слайд 0
  показывает три факта (`facts`) — у совсем нового они и так нули.
- `onboarding_needs_city` = нет ни `city`, ни координат (D-0.30: слайд «Твой город»).

Флаги подсказок и позиция — колонки `users`, ставятся идемпотентно (`WHERE … IS NULL`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.schemas.user import OnboardingFacts
from app.services import analytics, points_service, rating_service

ONBOARDING_VERSION = 2
# Аккаунт старше суток = «существующий» для слайда 0 (см. докстринг модуля).
EXISTING_AFTER = timedelta(hours=24)

Hint = Literal["shop_switcher", "free_disc"]
_HINT_COLUMNS = {
    "shop_switcher": User.shop_switcher_hint_seen_at,
    "free_disc": User.free_disc_tip_seen_at,
}

FeedPosition = Literal["main", "kids", "free"]


def required(user: User) -> bool:
    return user.onboarding_version < ONBOARDING_VERSION and get_settings().shop_feed_enabled


def existing(user: User, *, now: datetime | None = None) -> bool:
    return user.created_at <= (now or datetime.now(UTC)) - EXISTING_AFTER


def needs_city(user: User) -> bool:
    return not user.city and (user.lat is None or user.lon is None)


async def facts(session: AsyncSession, *, user_id: int) -> OnboardingFacts:
    """Три факта слайда 0: вещей выложено (без отклонённых), баланс, завершённых сделок."""
    items = await session.scalar(
        select(func.count())
        .select_from(Item)
        .where(Item.owner_id == user_id, Item.status != ItemStatus.REJECTED)
    )
    return OnboardingFacts(
        items=int(items or 0),
        points=await points_service.get_balance(session, user_id),
        deals=await rating_service.count_completed_deals(session, user_id=user_id),
    )


async def complete(session: AsyncSession, *, user: User) -> None:
    """`POST /users/me/onboarding/complete`: версия = 2. Идемпотентно — повтор ничего не пишет
    и события не плодит; понижения версии нет (WHERE < 2)."""
    flipped = await session.scalar(
        update(User)
        .where(User.id == user.id, User.onboarding_version < ONBOARDING_VERSION)
        .values(onboarding_version=ONBOARDING_VERSION)
        .returning(User.id)
    )
    if flipped is not None:
        analytics.emit(
            session,
            "onboarding_completed",
            props={"version": ONBOARDING_VERSION, "existing": existing(user)},
            actor=user.id,  # D-183
        )
        user.onboarding_version = ONBOARDING_VERSION


async def mark_hint_seen(session: AsyncSession, *, user_id: int, hint: Hint) -> None:
    """Подсказка показана. Ставится в момент ПОКАЗА (как `favorite_hint_seen_at`); повтор —
    no-op."""
    column = _HINT_COLUMNS[hint]
    await session.execute(
        update(User).where(User.id == user_id, column.is_(None)).values({column: func.now()})
    )


def visible_feed_position(user: User) -> str:
    """Позиция ленты, как её видит клиент. Пока Shop выключен — всегда `free`.

    Записать `main` можно было только при включённом флаге, но флаг на проде откатывают
    (`SHOP_FEED_ENABLED=false`), и сохранённая позиция продолжала приходить в профиле: клиент
    приземлялся в ленту, которой у него уже нет (QA 21.09, дефект 9). Колонку не трогаем —
    после обратного включения человек вернётся туда, где был.
    """
    if user.feed_position != "free" and not get_settings().shop_feed_enabled:
        return "free"
    return str(user.feed_position)


async def set_feed_position(session: AsyncSession, *, user: User, position: FeedPosition) -> None:
    """`PUT /users/me/feed-position`. Пока Shop выключен, сервер хранит только `free`: иначе после
    флипа флага человек приземлился бы в ленту, которой у его клиента ещё нет."""
    if position != "free" and not get_settings().shop_feed_enabled:
        raise AppError("shop_disabled", "Магазины пока недоступны.", 422)
    await session.execute(update(User).where(User.id == user.id).values(feed_position=position))
    user.feed_position = position
