"""D-166: промокоды для листовок — один код на многих, каждому один раз.

Отдельная ветка рядом с одноразовыми (D-151, `promo_service`). Общие с ними: формат и генерация
кода, HMAC под `PROMO_CODE_HMAC_KEY`, ручка `POST /promo/redeem` (сюда её передаёт
`promo_service.redeem`, когда хеша нет среди одноразовых), единый отказ `PromoInvalid` и тип строки
журнала `PROMO`. Своё: таблицы `promo_campaigns` / `promo_campaign_redemptions`, ключ журнала
`promo_campaign:{id}:{user_id}`, суточные бюджеты и порядок локов.

Инварианты (гейты PM/BA/security 29.09):
  · погашение — одна транзакция: user-лок → «уже гасил?» → строка кампании `FOR UPDATE` →
    глобальный лок эмиссии кампаний `(0x151, 1)` → `now()` транзакции → проверки → журнал →
    строка погашения → счётчик. Повторная попытка того же человека отсекается до строки кампании и
    не стоит в общей очереди. Одноразовый путь держит строку кода → user → `(0x151, 0)`: встречного
    ожидания у путей нет;
  · ожидание любого лока дольше `lock_timeout` — `PromoBusy` (503), а не отказ: человек с верным
    кодом не должен получать «недействителен» и +1 к счётчику неудач из-за очереди;
  · полного кода нет в логах, аналитике и журнале аудита; в CRM он отдаётся только отдельной
    ручкой показа, и каждый показ пишется в аудит.
"""

from __future__ import annotations

import base64
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import ColumnElement, Select, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import AdminAuditAction, PointsTxType
from app.models.points_transaction import PointsTransaction as PT
from app.models.promo_campaign import PromoCampaign, PromoCampaignRedemption
from app.models.user import User
from app.services import analytics, audit_service, points_service
from app.services.promo_service import (
    _LOCK_CLASS,
    PromoDisabled,
    PromoInvalid,
    Redeemed,
    _is_privileged,
    _msk_day_start,
    _user_lifetime,
    code_hash,
    format_code,
    generate_code,
    hash_taken,
)

_log = logging.getLogger("swap.promo")

MAX_REDEMPTIONS = 1000  # CHECK в БД тот же
MAX_TTL_DAYS = 365
DEFAULT_TTL_DAYS = 90
DEFAULT_DAILY_MAX_REDEMPTIONS = 30
# Лок эмиссии кампаний: тот же класс, что у одноразовых, другой id — бюджеты разные, очереди тоже.
_CAMPAIGN_EMISSION_LOCK_ID = 1
# Сколько погашение ждёт любой лок, прежде чем ответить «попробуй через минуту» (security M-2).
_LOCK_TIMEOUT_SQL = text("SET LOCAL lock_timeout = '3s'")
_LOCK_NOT_AVAILABLE = "55P03"
# Ключи журнала кампаний. `_` в LIKE — любой символ, поэтому экранирован.
_LEDGER_KEY_LIKE = "promo\\_campaign:%"

_CIPHER_INFO = b"swap/promo-campaign-code/v1"
_CIPHER_AAD = b"promo_campaigns.code_cipher"
_NONCE_LEN = 12

CampaignStatus = Literal["active", "exhausted", "expired", "revoked"]
StatusFilter = Literal["all", "active", "exhausted", "expired", "revoked"]


class PromoBusy(AppError):
    def __init__(self) -> None:
        super().__init__("promo_busy", "Сейчас много желающих. Попробуй ещё раз через минуту.", 503)


class CampaignNotFound(AppError):
    def __init__(self) -> None:
        super().__init__("not_found", "Кампания не найдена.", 404)


# ---- код: шифрование для показа владельцу -----------------------------------------------------


def _cipher_key(settings: Settings) -> bytes:
    """Свой ключ из того же секрета (HKDF с меткой назначения): HMAC-поиск и шифрование не делят
    один ключ, а ротация `PROMO_CODE_HMAC_KEY` гасит коды обоих видов разом, как и должна."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_CIPHER_INFO).derive(
        settings.promo_code_hmac_key.encode()
    )


def encrypt_code(settings: Settings, normalized: str) -> str:
    nonce = secrets.token_bytes(_NONCE_LEN)
    sealed = AESGCM(_cipher_key(settings)).encrypt(nonce, normalized.encode(), _CIPHER_AAD)
    return base64.urlsafe_b64encode(nonce + sealed).decode()


def decrypt_code(settings: Settings, cipher: str) -> str:
    raw = base64.urlsafe_b64decode(cipher.encode())
    plain = AESGCM(_cipher_key(settings)).decrypt(raw[:_NONCE_LEN], raw[_NONCE_LEN:], _CIPHER_AAD)
    return plain.decode()


def status_of(c: PromoCampaign, now: datetime) -> CampaignStatus:
    if c.revoked_at is not None:
        return "revoked"
    if c.expires_at <= now:
        return "expired"
    if c.redemptions_count >= c.max_redemptions:
        return "exhausted"
    return "active"


async def today_emitted(session: AsyncSession, now: datetime | None = None) -> int:
    """Σ погашений ВСЕХ кампаний с начала московских суток. Источник — журнал баллов."""
    since = _msk_day_start(now or datetime.now(UTC))
    total = await session.scalar(
        select(func.coalesce(func.sum(PT.amount), 0)).where(
            PT.type == PointsTxType.PROMO,
            PT.idempotency_key.like(_LEDGER_KEY_LIKE, escape="\\"),
            PT.created_at >= since,
        )
    )
    return int(total or 0)


async def _today_redemptions(session: AsyncSession, campaign_id: int, now: datetime) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(PromoCampaignRedemption)
        .where(
            PromoCampaignRedemption.campaign_id == campaign_id,
            PromoCampaignRedemption.created_at >= _msk_day_start(now),
        )
    )
    return int(n or 0)


# ---- выпуск ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Created:
    campaign: PromoCampaign
    display: str  # полный код XXXX-XXXX-XXXX


async def create(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    label: str,
    points: int,
    expires_in_days: int,
    max_redemptions: int,
    daily_max_redemptions: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> Created:
    if not settings.promo_code_hmac_key:
        raise PromoDisabled("Ключ промокодов не настроен (PROMO_CODE_HMAC_KEY).")
    now = datetime.now(UTC)
    async with sm() as session, session.begin():
        for _ in range(5):
            normalized = generate_code()
            digest = code_hash(settings, normalized)
            if not await hash_taken(session, digest):
                break
        else:  # pragma: no cover — коллизия на 59 битах
            raise AppError("promo_generate_failed", "Не удалось выпустить код, повтори.", 500)
        campaign = PromoCampaign(
            label=label,
            code_hash=digest,
            code_last4=normalized[-4:],
            code_cipher=encrypt_code(settings, normalized),
            points=points,
            expires_at=now + timedelta(days=expires_in_days),
            max_redemptions=max_redemptions,
            daily_max_redemptions=daily_max_redemptions,
            created_by_id=moderator_id,
        )
        session.add(campaign)
        await session.flush()
        # В `reason` только last4: ни кода, ни названия (в название вставят сам код, security L-4).
        audit_service.record(
            session,
            AdminAuditAction.PROMO_CAMPAIGN_CREATED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="promo_campaign",
            target_id=campaign.id,
            reason=f"last4={campaign.code_last4}",
            amount=points,
        )
    return Created(campaign=campaign, display=format_code(normalized))


# ---- погашение -------------------------------------------------------------------------------


def _is_lock_timeout(exc: DBAPIError) -> bool:
    orig = exc.orig
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == _LOCK_NOT_AVAILABLE


async def redeem_in(
    session: AsyncSession, settings: Settings, *, user_id: int, digest: str
) -> Redeemed | None:
    """Погасить кампанию внутри транзакции `promo_service.redeem`. None — хеша нет и среди
    кампаний (вызывающий отвечает `PromoInvalid`); любой содержательный отказ — `PromoInvalid`."""
    campaign_id = await session.scalar(
        select(PromoCampaign.id).where(PromoCampaign.code_hash == digest)
    )
    if campaign_id is None:
        return None
    try:
        await session.execute(_LOCK_TIMEOUT_SQL)
        # 1. получатель: дальше «уже гасил?» и пожизненная сумма читаются под его локом.
        await session.execute(select(func.pg_advisory_xact_lock(user_id)))
        already = await session.scalar(
            select(PromoCampaignRedemption.id).where(
                PromoCampaignRedemption.campaign_id == campaign_id,
                PromoCampaignRedemption.user_id == user_id,
            )
        )
        if already is not None:
            raise PromoInvalid()
        # 2. строка кампании: счётчик, потолок на код и отзыв видны только под ней.
        campaign = await session.scalar(
            select(PromoCampaign).where(PromoCampaign.id == campaign_id).with_for_update()
        )
        # 3. суточный бюджет всех кампаний — до чтения суточной суммы (TOCTOU).
        await session.execute(
            select(func.pg_advisory_xact_lock(_LOCK_CLASS, _CAMPAIGN_EMISSION_LOCK_ID))
        )
    except DBAPIError as exc:
        if _is_lock_timeout(exc):
            raise PromoBusy() from None
        raise
    if campaign is None:  # pragma: no cover — кампании не удаляются
        raise PromoInvalid()
    # Часы транзакции, как у одноразовых (D-151, L-2): те же, что проставят `created_at` строкам
    # журнала и погашения — сутки считаются по одним часам.
    now = await session.scalar(select(func.now())) or datetime.now(UTC)
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise PromoInvalid()
    if status_of(campaign, now) != "active":
        raise PromoInvalid()
    if _is_privileged(user, settings):
        raise PromoInvalid()
    if user.created_at > now - timedelta(hours=settings.promo_campaign_min_account_age_hours):
        raise PromoInvalid()
    if await _today_redemptions(session, campaign.id, now) >= campaign.daily_max_redemptions:
        raise PromoInvalid()
    if await _user_lifetime(session, user_id) + campaign.points > (
        settings.promo_user_lifetime_max_points
    ):
        raise PromoInvalid()
    if await today_emitted(session, now) + campaign.points > (
        settings.promo_campaign_daily_emission_max_points
    ):
        raise PromoInvalid()
    result = await points_service.apply_ledger_entry(
        session,
        user_id=user_id,
        tx_type=PointsTxType.PROMO,
        amount=campaign.points,
        idempotency_key=f"promo_campaign:{campaign.id}:{user_id}",
    )
    if not result.applied:  # pragma: no cover — «уже гасил» проверено под user-локом
        raise PromoInvalid()
    inserted = await session.execute(
        pg_insert(PromoCampaignRedemption)
        .values(campaign_id=campaign.id, user_id=user_id, points=campaign.points)
        .on_conflict_do_nothing(constraint="uq_promo_campaign_redemption_user")
        .returning(PromoCampaignRedemption.id)
    )
    if inserted.scalar_one_or_none() is None:  # pragma: no cover — то же, третий уровень
        raise PromoInvalid()
    campaign.redemptions_count += 1
    # D-60: без user_id и без кода; `campaign_id` — атрибуция листовки.
    analytics.emit(
        session,
        "promo_campaign_redeemed",
        props={"points": campaign.points, "campaign_id": campaign.id},
    )
    _log.info(
        "promo campaign redeemed campaign_id=%s user=%s points=%s",
        campaign.id,
        user_id,
        campaign.points,
    )
    return Redeemed(points=campaign.points, balance=result.balance)


# ---- CRM: список, показ кода, отзыв, погасившие ----------------------------------------------


@dataclass(frozen=True)
class Row:
    campaign: PromoCampaign
    created_by_name: str | None
    today_redemptions: int


_Creator = aliased(User)


def _rows_query() -> Select[tuple[PromoCampaign, str | None]]:
    return select(PromoCampaign, _Creator.name).outerjoin(
        _Creator, _Creator.id == PromoCampaign.created_by_id
    )


async def _today_by_campaign(
    session: AsyncSession, ids: list[int], now: datetime
) -> dict[int, int]:
    if not ids:
        return {}
    result = await session.execute(
        select(PromoCampaignRedemption.campaign_id, func.count())
        .where(
            PromoCampaignRedemption.campaign_id.in_(ids),
            PromoCampaignRedemption.created_at >= _msk_day_start(now),
        )
        .group_by(PromoCampaignRedemption.campaign_id)
    )
    return {int(cid): int(n) for cid, n in result.all()}


async def _row(session: AsyncSession, campaign_id: int, now: datetime) -> Row:
    found = (await session.execute(_rows_query().where(PromoCampaign.id == campaign_id))).one()
    today = await _today_by_campaign(session, [campaign_id], now)
    return Row(
        campaign=found[0], created_by_name=found[1], today_redemptions=today.get(campaign_id, 0)
    )


async def list_campaigns(
    session: AsyncSession, *, status: StatusFilter, page: int, limit: int
) -> tuple[list[Row], int]:
    now = datetime.now(UTC)
    live = [PromoCampaign.revoked_at.is_(None), PromoCampaign.expires_at > now]
    conds: list[ColumnElement[bool]] = []
    if status == "revoked":
        conds = [PromoCampaign.revoked_at.is_not(None)]
    elif status == "expired":
        conds = [PromoCampaign.revoked_at.is_(None), PromoCampaign.expires_at <= now]
    elif status == "exhausted":
        conds = [*live, PromoCampaign.redemptions_count >= PromoCampaign.max_redemptions]
    elif status == "active":
        conds = [*live, PromoCampaign.redemptions_count < PromoCampaign.max_redemptions]
    total = await session.scalar(select(func.count()).select_from(PromoCampaign).where(*conds))
    result = await session.execute(
        _rows_query()
        .where(*conds)
        .order_by(PromoCampaign.created_at.desc(), PromoCampaign.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    found = result.all()
    today = await _today_by_campaign(session, [r[0].id for r in found], now)
    rows = [
        Row(campaign=r[0], created_by_name=r[1], today_redemptions=today.get(r[0].id, 0))
        for r in found
    ]
    return rows, int(total or 0)


async def reveal_code(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    campaign_id: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> str:
    """Полный код для допечатки листовки. Каждый показ — строка аудита (security M-1)."""
    async with sm() as session, session.begin():
        campaign = await session.get(PromoCampaign, campaign_id)
        if campaign is None:
            raise CampaignNotFound()
        display = format_code(decrypt_code(settings, campaign.code_cipher))
        audit_service.record(
            session,
            AdminAuditAction.PROMO_CAMPAIGN_CODE_REVEALED,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="promo_campaign",
            target_id=campaign.id,
            reason=f"last4={campaign.code_last4}",
        )
    return display


async def revoke(
    sm: async_sessionmaker[AsyncSession],
    *,
    campaign_id: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> Row:
    """Остановить будущие погашения; прошлые остаются. Строка кампании под `FOR UPDATE` — та же,
    что у погашения: параллельное погашение либо успевает до отзыва, либо видит его (BA 29.09)."""
    async with sm() as session, session.begin():
        campaign = await session.scalar(
            select(PromoCampaign).where(PromoCampaign.id == campaign_id).with_for_update()
        )
        if campaign is None:
            raise CampaignNotFound()
        if campaign.revoked_at is None:  # повтор — тихий, без второй строки аудита
            campaign.revoked_at = datetime.now(UTC)
            campaign.revoked_by_id = moderator_id
            audit_service.record(
                session,
                AdminAuditAction.PROMO_CAMPAIGN_REVOKED,
                moderator_id=moderator_id,
                moderator_ip=moderator_ip,
                target_type="promo_campaign",
                target_id=campaign.id,
                reason=f"last4={campaign.code_last4}",
                amount=campaign.points,
            )
        await session.flush()
        return await _row(session, campaign.id, datetime.now(UTC))


@dataclass(frozen=True)
class RedemptionRow:
    user_id: int | None
    user_name: str | None
    points: int
    created_at: datetime


async def list_redemptions(
    session: AsyncSession, *, campaign_id: int, page: int, limit: int
) -> tuple[list[RedemptionRow], int]:
    """Кто и когда погасил — след для расследования утечки кода (BA 29.09)."""
    if await session.get(PromoCampaign, campaign_id) is None:
        raise CampaignNotFound()
    total = await session.scalar(
        select(func.count())
        .select_from(PromoCampaignRedemption)
        .where(PromoCampaignRedemption.campaign_id == campaign_id)
    )
    result = await session.execute(
        select(PromoCampaignRedemption, User.name)
        .outerjoin(User, User.id == PromoCampaignRedemption.user_id)
        .where(PromoCampaignRedemption.campaign_id == campaign_id)
        .order_by(PromoCampaignRedemption.created_at.desc(), PromoCampaignRedemption.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    rows = [
        RedemptionRow(user_id=r.user_id, user_name=name, points=r.points, created_at=r.created_at)
        for r, name in result.all()
    ]
    return rows, int(total or 0)
