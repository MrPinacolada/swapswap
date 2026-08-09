"""D-86: посевные («сервисные») аккаунты — заведение, список и пауза.

Владелец собирает вещи на выездном расхламлении и публикует их все с одного аккаунта; в ленте
это выглядит так, будто отдаёт один человек. Посевные аккаунты дают разнообразие, оставаясь
честными: флаг `is_seed` ВИДЕН пользователю — приложение рисует пометку «сервисный профиль».
Скрытую подмену личности завернули legal-гейт (ст. 152.1 ГК за чужие лица на аватарах,
impersonation в правилах App Store) и PM-гейт (одна вскрывшаяся подмена на альфе стоит доверия
ко всему продукту).

Здесь ТОЛЬКО то, что нельзя сделать пользовательской ручкой: завести аккаунт (аутентифицироваться
ещё некем), поставить согласия как явное действие модератора, поставить на паузу. Имя, био,
аватар и точка на карте правятся обычными `/users/me*` через seed-токен — там живут склонение
падежей, валидация города и конвейер картинок, и второй копии у них быть не должно.

Жёсткого потолка на число аккаунтов нет сознательно: владелец 2026-08-09 сказал, что ведёт
количество сам. BA-гейт предлагал cap против «дисциплины оператора», но оператор здесь — сам
владелец, и он эту ответственность взял.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.deal import Deal
from app.models.enums import LIVE_DEAL_STATUSES, DealStatus, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.models.user_consent import UserConsent

SEED_PHONE_PREFIX = "seed:"


def seed_phone(slug: str) -> str:
    """Телефон посевного аккаунта. НЕ похож на настоящий намеренно.

    E.164-подобный плейсхолдер однажды достанется реальному абоненту: он войдёт по SMS и получит
    чужой аккаунт с живыми сделками и балансом. С этим форматом `/auth/*` недостижим структурно —
    `normalize_phone` вырезает буквы, и остаток не проходит проверку номера.
    """
    return f"{SEED_PHONE_PREFIX}{slug}"


def is_seed_phone(phone: str) -> bool:
    return phone.startswith(SEED_PHONE_PREFIX)


async def create(
    session: AsyncSession, s: Settings, *, slug: str, name: str, city: str, bio: str | None
) -> User:
    """Завести посевной аккаунт. Согласия проставляет модератор — явным действием, а не имитацией
    того, что их «дал» человек, которого не существует.

    Зачем они вообще: `trans_border_consent` гейтит загрузку вещи (фото едут внешнему модератору),
    `geo_consent` — запись точной точки. Без них первая же публикация упрётся в 422.
    """
    phone = seed_phone(slug)
    if await session.scalar(select(User.id).where(User.phone == phone)):
        raise AppError("seed_slug_taken", f"Аккаунт со слагом «{slug}» уже есть.", 409)

    user = User(
        phone=phone,
        name=name,
        bio=bio,
        city=city,
        district=city,  # гео-фолбэк D-17 работает по городу; точку владелец ставит потом сам
        is_seed=True,
        trans_border_consent=True,
        geo_consent=True,
        consent_given_at=datetime.now(UTC),
        consent_version=s.consent_version,
    )
    session.add(user)
    await session.flush()
    # Строка в append-only журнале согласий: по посевному аккаунту предъявить «кто и когда
    # согласился» иначе нечего, а журнал обязан оставаться полным. `phone_pd=False` — телефона
    # у него нет, и записывать обратное значило бы врать собственному аудиту.
    session.add(
        UserConsent(
            user_id=user.id,
            consent_version=s.consent_version,
            phone_pd=False,
            geo_pd=True,
            trans_border=True,
            age18=True,
            tos=True,
            platform="admin",
        )
    )
    return user


async def get_seed(session: AsyncSession, user_id: int) -> User:
    """Посевной аккаунт по id. Проверка `is_seed` — здесь, в одном месте: иначе одна забытая
    проверка в новом роуте превращает админскую ручку в правку чужого реального профиля."""
    user = await session.get(User, user_id)
    if user is None or not user.is_seed or user.deleted_at is not None:
        raise AppError("seed_not_found", "Посевной аккаунт не найден.", 404)
    return user


async def set_disabled(session: AsyncSession, user_id: int, *, disabled: bool) -> User:
    """Пауза и снятие паузы.

    Пауза НЕ трогает уже опубликованные вещи и живые сделки — они донашиваются штатно. Это и
    отличает её от удаления: удаление форсит открытые вещи в REJECTED, то есть обрывает
    договорённости с реальными людьми, которые уже ждут встречи.
    """
    user = await get_seed(session, user_id)
    user.seed_disabled_at = datetime.now(UTC) if disabled else None
    return user


async def list_all(session: AsyncSession) -> list[tuple[User, int, int, int, int]]:
    """(аккаунт, вещей активных, вещей всего, сделок живых, сделок завершённых).

    Счётчики считаются подзапросами в одном заходе, а не циклом по аккаунтам: их единицы, но
    N+1 в админке — это привычка, которая потом переезжает в горячий код.
    """
    items_active = (
        select(func.count(Item.id))
        .where(Item.owner_id == User.id, Item.status == ItemStatus.ACTIVE)
        .correlate(User)
        .scalar_subquery()
    )
    items_total = (
        select(func.count(Item.id))
        .where(Item.owner_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )
    deals_live = (
        select(func.count(Deal.id))
        .where(Deal.giver_id == User.id, Deal.status.in_(LIVE_DEAL_STATUSES))
        .correlate(User)
        .scalar_subquery()
    )
    deals_done = (
        select(func.count(Deal.id))
        .where(Deal.giver_id == User.id, Deal.status == DealStatus.COMPLETED)
        .correlate(User)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(User, items_active, items_total, deals_live, deals_done)
        .where(User.is_seed.is_(True), User.deleted_at.is_(None))
        .order_by(User.id)
    )
    return [(r[0], r[1], r[2], r[3], r[4]) for r in rows.all()]
