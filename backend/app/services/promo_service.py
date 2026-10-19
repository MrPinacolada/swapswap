"""D-151: одноразовые промокоды на баллы — выпуск, погашение, отзыв, список для CRM.

Промокоды для листовок (D-166, один код на многих) живут в `promo_campaign_service`: общие с
этим модулем только формат кода, HMAC, ручка погашения и тип строки журнала. Код, которого нет
среди одноразовых, `redeem` передаёт туда — со своим порядком локов.

Инварианты (гейты PM/BA/security 2026-09-24):
  · код в открытом виде существует ровно один раз — в ответе на создание. В БД — HMAC под
    `PROMO_CODE_HMAC_KEY` + last4; в журнал аудита, логи, аналитику и тексты исключений код не
    попадает никогда (ни полный, ни введённый пользователем);
  · погашение — одна транзакция `points_service.atomic`: строка кода `FOR UPDATE` → advisory-лок
    получателя → глобальный advisory-лок промо → проверки → `apply_ledger_entry(PROMO)` → отметка
    погашения. Порядок блокировок один на всех путях промо, встречного пути нет → цикла нет;
    user-lock в остальном коде берётся без кода и без глобального лока промо;
  · ВСЕ содержательные отказы — один и тот же `PromoInvalid`: снаружи не отличить «нет такого
    кода» от «погашен», «истёк», «отозван», «вы модератор» и «исчерпан лимит». Иначе ручка —
    оракул существования кода.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.db import atomic
from app.core.errors import AppError
from app.models.enums import AdminAuditAction, PointsTxType
from app.models.points_transaction import PointsTransaction as PT
from app.models.promo_campaign import PromoCampaign
from app.models.promo_code import PromoCode
from app.models.user import User, is_admin_phone
from app.services import analytics, audit_service, points_service

_log = logging.getLogger("swap.promo")

MSK = ZoneInfo("Europe/Moscow")
# Crockford base32 без 0/O/1/I/L: в самом Crockford уже нет I/L/O/U, убираем ещё 0 и 1 — их
# путают с O/I/L при наборе с экрана. 30 символов × 12 позиций ≈ 59 бит.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LEN = 12
# Класс двухключевого advisory-лока (свой keyspace, с `pg_advisory_xact_lock(user_id)` не
# пересекается): глобальный лок суточной эмиссии промо.
_LOCK_CLASS = 0x151  # «D-151»
_EMISSION_LOCK_ID = 0

PromoStatus = Literal["active", "redeemed", "revoked", "expired"]
StatusFilter = Literal["all", "active", "redeemed", "revoked", "expired"]


class PromoInvalid(AppError):
    def __init__(self) -> None:
        super().__init__("promo_invalid", "Промокод недействителен.", 400)


class PromoDisabled(AppError):
    def __init__(self, message: str = "Промокоды сейчас не принимаются.") -> None:
        super().__init__("promo_disabled", message, 503)


class PromoAlreadyRedeemed(AppError):
    def __init__(self) -> None:
        super().__init__("promo_already_redeemed", "Промокод уже погашен — отзывать нечего.", 409)


class PromoNotFound(AppError):
    def __init__(self) -> None:
        super().__init__("not_found", "Промокод не найден.", 404)


# ---- код: генерация, нормализация, хеш -------------------------------------------------------


def generate_code() -> str:
    """Нормализованный код (12 символов без дефисов). CSPRNG — `secrets.choice`."""
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))


def format_code(normalized: str) -> str:
    """XXXX-XXXX-XXXX — так код показывается человеку."""
    return "-".join(normalized[i : i + 4] for i in range(0, len(normalized), 4))


def normalize(raw: str) -> str:
    """Верхний регистр, без пробельных символов и дефисов (включая типографские тире)."""
    return "".join(ch for ch in raw.upper() if not ch.isspace() and ch not in "-‐‑‒–—")


def code_hash(settings: Settings, normalized: str) -> str:
    return hmac.new(
        settings.promo_code_hmac_key.encode(), normalized.encode(), hashlib.sha256
    ).hexdigest()


def status_of(code: PromoCode, now: datetime) -> PromoStatus:
    if code.redeemed_at is not None:
        return "redeemed"
    if code.revoked_at is not None:
        return "revoked"
    if code.expires_at <= now:
        return "expired"
    return "active"


def _msk_day_start(now: datetime) -> datetime:
    local = now.astimezone(MSK)
    return datetime.combine(local.date(), time.min, tzinfo=MSK).astimezone(UTC)


async def today_emitted(session: AsyncSession, now: datetime | None = None) -> int:
    """Σ погашений ОДНОРАЗОВЫХ кодов по всем пользователям с начала московских суток. Источник —
    журнал баллов; одноразовые отличаются ключом `promo:{id}`. Кампании (D-166, ключ
    `promo_campaign:…`) сюда не входят: у них свой суточный бюджет, иначе пять погашений листовки
    закрывали бы одноразовые коды до полуночи (security 29.09, H-1)."""
    since = _msk_day_start(now or datetime.now(UTC))
    total = await session.scalar(
        select(func.coalesce(func.sum(PT.amount), 0)).where(
            PT.type == PointsTxType.PROMO,
            PT.idempotency_key.like("promo:%"),
            PT.created_at >= since,
        )
    )
    return int(total or 0)


async def hash_taken(session: AsyncSession, digest: str) -> bool:
    """Хеш уже занят кодом любого вида. Погашение ищет его сначала у одноразовых, потом у
    кампаний: совпади он между таблицами, один код молча перекрыл бы другой (BA 29.09)."""
    for model in (PromoCode, PromoCampaign):
        if await session.scalar(select(model.id).where(model.code_hash == digest)) is not None:
            return True
    return False


async def _user_lifetime(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(PT.amount), 0)).where(
            PT.user_id == user_id, PT.type == PointsTxType.PROMO
        )
    )
    return int(total or 0)


def _is_privileged(user: User, settings: Settings) -> bool:
    """Модераторы (и супер-админ, и учётки операторов CRM) коды не гасят вообще: тот, кто их
    выпускает, не должен иметь пути начислить баллы себе. Посевные аккаунты — тоже: их ведёт
    владелец, и баллы на них — эмиссия самому себе."""
    return bool(
        user.is_moderator
        or is_admin_phone(user.phone)
        or (settings.admin_user_id > 0 and user.id == settings.admin_user_id)
        or user.is_seed
    )


# ---- выпуск ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Created:
    code: PromoCode
    display: str  # полный код XXXX-XXXX-XXXX — только для ответа на создание


async def create(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    points: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> Created:
    if not settings.promo_code_hmac_key:
        raise PromoDisabled("Ключ промокодов не настроен (PROMO_CODE_HMAC_KEY).")
    now = datetime.now(UTC)
    async with sm() as session, session.begin():
        # Коллизия HMAC на 59 битах невероятна, но UNIQUE всё равно проверяем явно: 500 на
        # кнопке «Создать» из-за одного шанса на 10^17 не нужен.
        for _ in range(5):
            normalized = generate_code()
            digest = code_hash(settings, normalized)
            if not await hash_taken(session, digest):
                break
        else:  # pragma: no cover
            raise AppError("promo_generate_failed", "Не удалось выпустить код, повтори.", 500)
        code = PromoCode(
            code_hash=digest,
            code_last4=normalized[-4:],
            points=points,
            expires_at=now + timedelta(days=settings.promo_code_ttl_days),
            created_by_id=moderator_id,
        )
        session.add(code)
        await session.flush()
        audit_service.record(
            session,
            AdminAuditAction.PROMO_CODE_CREATED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="promo_code",
            target_id=code.id,
            reason=f"last4={code.code_last4}",
            amount=points,
        )
    return Created(code=code, display=format_code(normalized))


# ---- погашение -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Redeemed:
    points: int
    balance: int


async def redeem(
    sm: async_sessionmaker[AsyncSession], settings: Settings, *, user_id: int, raw_code: str
) -> Redeemed:
    """Погасить код. Любой содержательный отказ — `PromoInvalid` (транзакция откатывается)."""
    normalized = normalize(raw_code)
    if len(normalized) != CODE_LEN or any(ch not in ALPHABET for ch in normalized):
        raise PromoInvalid()
    digest = code_hash(settings, normalized)
    async with atomic(sm) as session:
        # 1. строка кода под замком: параллельное погашение того же кода ждёт здесь и видит
        #    уже проставленный `redeemed_at`.
        code = await session.scalar(
            select(PromoCode).where(PromoCode.code_hash == digest).with_for_update()
        )
        if code is None:
            # D-166: не одноразовый — может быть кодом листовки. Локов этот путь ещё не взял
            # (FOR UPDATE по пустой выборке ничего не держит), дальше порядок кампаний.
            from app.services import promo_campaign_service  # цикл: тот модуль берёт хелперы отсюда

            campaign = await promo_campaign_service.redeem_in(
                session, settings, user_id=user_id, digest=digest
            )
            if campaign is None:
                raise PromoInvalid()
            return campaign
        # 2. получатель — тот же лок, что берёт `apply_ledger_entry` (реентерабелен); берём ДО
        #    чтения пожизненной суммы, иначе два разных кода одного человека проскочат лимит.
        await session.execute(select(func.pg_advisory_xact_lock(user_id)))
        # 3. глобальный лок эмиссии — ДО чтения суточной суммы (TOCTOU, как у реферального капа).
        await session.execute(select(func.pg_advisory_xact_lock(_LOCK_CLASS, _EMISSION_LOCK_ID)))
        # Часы — те же, что проставят `created_at` строке журнала (`now()` = начало транзакции),
        # а не питоновские после локов: иначе на стыке московских суток погашение считалось бы
        # в одни сутки, а строка журнала ложилась бы в другие (security 24.09, L-2).
        now = await session.scalar(select(func.now())) or datetime.now(UTC)
        user = await session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise PromoInvalid()
        if status_of(code, now) != "active":
            raise PromoInvalid()
        if _is_privileged(user, settings):
            raise PromoInvalid()
        if user.created_at > now - timedelta(hours=settings.promo_min_account_age_hours):
            raise PromoInvalid()
        if await _user_lifetime(session, user_id) + code.points > (
            settings.promo_user_lifetime_max_points
        ):
            raise PromoInvalid()
        if await today_emitted(session, now) + code.points > (
            settings.promo_daily_emission_max_points
        ):
            raise PromoInvalid()
        result = await points_service.apply_ledger_entry(
            session,
            user_id=user_id,
            tx_type=PointsTxType.PROMO,
            amount=code.points,
            idempotency_key=f"promo:{code.id}",
        )
        if not result.applied:  # pragma: no cover — строка кода под FOR UPDATE, ключ по её id
            raise PromoInvalid()
        code.redeemed_by_id = user_id
        code.redeemed_at = now
        # D-60: без user_id и без кода — только номинал.
        analytics.emit(session, "promo_redeemed", props={"points": code.points})
        _log.info("promo redeemed code_id=%s user=%s points=%s", code.id, user_id, code.points)
        return Redeemed(points=code.points, balance=result.balance)


# ---- отзыв и список (CRM) --------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    code: PromoCode
    created_by_name: str | None
    redeemed_by_name: str | None


_Creator = aliased(User)
_Redeemer = aliased(User)


def _rows_query() -> Select[tuple[PromoCode, str | None, str | None]]:
    return (
        select(PromoCode, _Creator.name, _Redeemer.name)
        .outerjoin(_Creator, _Creator.id == PromoCode.created_by_id)
        .outerjoin(_Redeemer, _Redeemer.id == PromoCode.redeemed_by_id)
    )


async def revoke(
    sm: async_sessionmaker[AsyncSession],
    *,
    code_id: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> Row:
    async with sm() as session, session.begin():
        code = await session.scalar(
            select(PromoCode).where(PromoCode.id == code_id).with_for_update()
        )
        if code is None:
            raise PromoNotFound()
        if code.redeemed_at is not None:
            raise PromoAlreadyRedeemed()
        if code.revoked_at is None:  # повторный отзыв — тихий повтор без второй строки журнала
            code.revoked_at = datetime.now(UTC)
            code.revoked_by_id = moderator_id
            audit_service.record(
                session,
                AdminAuditAction.PROMO_CODE_REVOKED,
                moderator_id=moderator_id,
                moderator_ip=moderator_ip,
                target_type="promo_code",
                target_id=code.id,
                reason=f"last4={code.code_last4}",
                amount=code.points,
            )
        await session.flush()
        row = (await session.execute(_rows_query().where(PromoCode.id == code.id))).one()
        return Row(code=row[0], created_by_name=row[1], redeemed_by_name=row[2])


async def list_codes(
    session: AsyncSession, *, status: StatusFilter, page: int, limit: int
) -> tuple[list[Row], int]:
    now = datetime.now(UTC)
    conds: list[ColumnElement[bool]] = []
    if status == "redeemed":
        conds = [PromoCode.redeemed_at.is_not(None)]
    elif status == "revoked":
        conds = [PromoCode.redeemed_at.is_(None), PromoCode.revoked_at.is_not(None)]
    elif status == "expired":
        conds = [
            PromoCode.redeemed_at.is_(None),
            PromoCode.revoked_at.is_(None),
            PromoCode.expires_at <= now,
        ]
    elif status == "active":
        conds = [
            PromoCode.redeemed_at.is_(None),
            PromoCode.revoked_at.is_(None),
            PromoCode.expires_at > now,
        ]
    total = await session.scalar(select(func.count()).select_from(PromoCode).where(*conds))
    result = await session.execute(
        _rows_query()
        .where(*conds)
        .order_by(PromoCode.created_at.desc(), PromoCode.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    rows = [Row(code=r[0], created_by_name=r[1], redeemed_by_name=r[2]) for r in result.all()]
    return rows, int(total or 0)
