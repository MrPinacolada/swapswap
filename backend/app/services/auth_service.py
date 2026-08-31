"""Auth domain logic — turn a verified phone into a user (+ one-time signup bonus +
explicit 152-ФЗ consent capture, D-28).

Race-safe under concurrent first-verifies: the user is upserted ON CONFLICT(phone), the
signup bonus is idempotent (grant_signup_bonus → applied=True only once), and the consent
audit row + denormalized snapshot are written, all inside one atomic transaction.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token, create_refresh_token, decode_refresh_token
from app.models.item import Item
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import analytics
from app.services.points_service import atomic, grant_signup_bonus


@dataclass(frozen=True)
class ConsentCapture:
    """The validated consent to persist (the handler has already enforced the required
    flags + version match). doc_hash_* pin the exact text the subject accepted."""

    version: str
    phone_pd: bool
    geo_pd: bool
    trans_border: bool
    age18: bool
    tos: bool
    platform: str | None
    doc_hash_pp: str | None
    doc_hash_tos: str | None


async def get_or_create_user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    signup_bonus: int,
    consent_version: str,
) -> tuple[int, bool, bool]:
    """Return (user_id, is_new_user, consent_required). No consent is captured here (B-08):
    the user authenticates first (phone = contract basis, ст.6 ч.1 п.5); 152-ФЗ consent is
    submitted post-login via submit_consent. is_new_user is True only on the phone's first-ever
    verification (the one time SIGNUP_BONUS is credited). consent_required = no consent on file
    OR a stale version (→ the mobile ConsentGate fires)."""
    async with atomic(sm) as session:
        await session.execute(
            pg_insert(User).values(phone=phone).on_conflict_do_nothing(index_elements=["phone"])
        )
        row = (
            await session.execute(
                select(User.id, User.consent_given_at, User.consent_version).where(
                    User.phone == phone
                )
            )
        ).one_or_none()
        if row is None:  # unreachable after the upsert; keeps types honest
            raise AppError("user_create_failed", "Не удалось создать профиль.", 500)
        bonus = await grant_signup_bonus(session, row.id, signup_bonus)
        analytics.emit(session, "sms_verified", props={"is_new_user": bonus.applied})
        consent_required = row.consent_given_at is None or row.consent_version != consent_version
        return row.id, bonus.applied, consent_required


async def deleted_user_id(sm: async_sessionmaker[AsyncSession], phone: str) -> int | None:
    """QS-L3: the id of a SOFT-DELETED account for this phone, or None. The phone is still plaintext
    (unique) until the 30d pseudonymization worker HMACs it, so a match here = the same identified
    person re-authenticating within the reactivation window (D-33 gate)."""
    async with sm() as session:
        uid = await session.scalar(
            select(User.id).where(User.phone == phone, User.deleted_at.is_not(None))
        )
        return int(uid) if uid is not None else None


async def reactivate(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """QS-L3 (D-33 gate: PM=reactivate + legal=proceed-with-safeguards): restore a soft-deleted
    account after the user's EXPLICIT «Восстановить аккаунт?» confirmation. Clears deleted_at and
    audits the event; consent was nulled at deletion, so consent_required is True → the ConsentGate
    forces fresh re-consent before anything resumes. Purged artifacts (avatar/items/geo) stay purged
    — the user re-enters them. Idempotent: an already-active row is a no-op."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.deleted_at is None:
            return  # gone / already active
        user.deleted_at = None
        # Anonymized funnel signal (no user_id — analytics is PD-free by design, D-34). The per-user
        # accountability legal asked for is the forced re-consent UserConsent row written after
        # (consent_required=True → ConsentGate → /users/me/consent) — an append-only audit.
        analytics.emit(session, "account_reactivated")


async def get_token_version(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    """Current refresh-token family version (B-07) — embedded as `tv` in a new refresh."""
    async with sm() as session:
        return await session.scalar(select(User.token_version).where(User.id == user_id)) or 0


async def bump_token_version(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """Revoke the whole refresh-token family (detected reuse/theft, logout-all): bumping `tv` makes
    every outstanding refresh fail its version check (B-07)."""
    async with sm() as session, session.begin():
        await session.execute(
            update(User).where(User.id == user_id).values(token_version=User.token_version + 1)
        )


async def rotate_refresh(
    sm: async_sessionmaker[AsyncSession], redis: Redis, refresh_token: str
) -> tuple[str, str]:
    """Validate a refresh token, detect reuse, rotate (B-07). Returns (access, new_refresh) or
    raises AppError (401/403). Single-use: the old `jti` is spent in a Valkey set; a replay of a
    spent jti is treated as theft → the whole family is revoked via token_version."""
    try:
        claims = decode_refresh_token(refresh_token)
    except jwt.InvalidTokenError as e:
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401) from e

    # QS-M3 (B-65): claim the jti ATOMICALLY (SET NX EX) as the single-use spend, BEFORE minting.
    # The old exists()→…→set() was a TOCTOU: two concurrent redemptions of the same token both saw
    # the jti un-spent and both minted a family, defeating theft-detection. Now the first redemption
    # wins the claim; any concurrent/replayed redemption of the same jti fails to claim → reuse.
    spent_key = f"rt:spent:{claims.jti}"
    ttl = max(1, claims.exp - int(time.time()))  # spend the old jti for its remaining life
    claimed = await redis.set(spent_key, "1", nx=True, ex=ttl)
    if not claimed:
        await bump_token_version(sm, claims.user_id)  # replay of a rotated-away token → revoke all
        raise AppError(
            "token_reuse", "Сессия отозвана из соображений безопасности. Войди заново.", 401
        )

    async with sm() as session:
        user = await session.get(User, claims.user_id)
        if user is None or user.deleted_at is not None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if claims.token_version != user.token_version:
            raise AppError("unauthorized", "Сессия истекла, войди заново.", 401)
        tv = user.token_version

    return (
        create_access_token(claims.user_id, token_version=tv),  # QS-L1: carry tv for revocation
        create_refresh_token(claims.user_id, token_version=tv),
    )


async def submit_consent(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, capture: ConsentCapture
) -> None:
    """Persist post-login 152-ФЗ consent (B-08, D-28): append the audit row + refresh the User
    snapshot (denormalized consent_given_at/version + trans_border/geo gates), atomically. The
    handler has already enforced required flags + version. Re-submitting (e.g. granting geo
    later) just appends another audit row and re-stamps the snapshot — gate reads the snapshot."""
    now = datetime.now(UTC)
    async with atomic(sm) as session:
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=capture.version,
                phone_pd=capture.phone_pd,
                geo_pd=capture.geo_pd,
                trans_border=capture.trans_border,
                age18=capture.age18,
                tos=capture.tos,
                doc_hash_pp=capture.doc_hash_pp,
                doc_hash_tos=capture.doc_hash_tos,
                platform=capture.platform,
            )
        )
        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                consent_given_at=now,
                consent_version=capture.version,
                trans_border_consent=capture.trans_border,
                geo_consent=capture.geo_pd,
            )
        )
        if not capture.geo_pd:
            # M1 (security-audit / D-43 promise «при отзыве геосогласия точка удаляется»): a geo
            # consent withdrawal purges the private pickup point on the user's still-pinned items,
            # so the obfuscated circle stops being emitted at once (retention covers terminal ones).
            await session.execute(
                update(Item)
                .where(Item.owner_id == user_id, Item.geo_pinned.is_(True))
                .values(lat=None, lon=None, geo_pinned=False)
            )
        analytics.emit(
            session,
            "consent_granted",
            props={
                "version": capture.version,
                "geo_pd": capture.geo_pd,
                "trans_border": capture.trans_border,
                "platform": capture.platform,
            },
        )


async def grant_tryon_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Capture the point-of-use Цель 5 consent for try-on (B-13/D-37): flip the User.tryon_consent
    fast gate + append a UserConsent audit row (tryon=True) carrying the user's CURRENT other flags
    forward. This is specific, informed consent at the moment the body photo is first sent abroad —
    legally stronger than a global re-consent bump. Re-granting just appends another audit row."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,  # contract basis (ст.6 ч.1 п.5) — always logged true
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,  # gated at registration; a using account has accepted it
                tos=True,
                tryon=True,
                telegram=user.telegram_consent,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.tryon_consent = True
        analytics.emit(session, "tryon_consent_granted", props={"platform": platform})


async def grant_trans_border_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Точечное согласие Цели 4 (фото вещи → зарубежный модератор), выданное В МОМЕНТ отказа.

    Зачем отдельная ручка, а не повторный POST /users/me/consent: тот перезаписывает ВСЕ цели
    разом, и отправка `geo_pd=false` (клиент не знает текущего значения) молча отозвала бы
    геосогласие вместе с точками самовывоза. Здесь остальные флаги переносятся из БД, а меняется
    ровно тот, из-за которого пришёл отказ.

    До этого вернуть снятую на старте галку было НЕЧЕМ: гейт согласий больше не показывался, а
    алерт при публикации звал в настройки профиля, где такого экрана нет (owner 2026-08-06).
    Зеркало grant_tryon_consent: флип быстрого гейта + append-only строка аудита."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,  # contract basis (ст.6 ч.1 п.5) — always logged true
                geo_pd=user.geo_consent,
                trans_border=True,
                age18=True,  # gated at registration; a using account has accepted it
                tos=True,
                tryon=user.tryon_consent,
                telegram=user.telegram_consent,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.trans_border_consent = True
        analytics.emit(session, "trans_border_consent_granted", props={"platform": platform})


async def grant_telegram_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Point-of-use согласие на Telegram-канал (D-65 FR-6 / D-55 PR-B2): трансграничная передача
    chat_id + фактов событий в Telegram FZ-LLC (ОАЭ). Зеркало grant_tryon_consent: флип
    fast-гейта + append-only аудит-строка (telegram=True) с текущими остальными флагами.
    Берётся В МОМЕНТ подключения бота (кнопка в приложении), до выдачи link-токена."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=True,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.telegram_consent = True
        analytics.emit(session, "telegram_consent_granted", props={"platform": platform})


async def grant_push_transborder_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Point-of-use согласие на ДОСТАВКУ ПУШЕЙ через зарубежные сервисы (D-129): FCM — Google
    LLC (США), APNs — Apple Inc. (США). Берётся в момент праймера, ДО системного диалога.

    Почему отдельное, а не фото-галка: предмет `trans_border_consent` зафиксирован дословно как
    *фотографии* (privacy.md / pd-consent.md). Разрешив отдать фото вещи vision-провайдеру,
    человек не разрешал отдавать Google идентификатор своего устройства — отправка под тем
    флагом была бы обработкой без согласия. Зеркало grant_telegram_consent: флип быстрого гейта
    + append-only строка аудита с текущими остальными флагами."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=user.telegram_consent,
                push_transborder=True,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.push_transborder_consent = True
        analytics.emit(session, "push_transborder_consent_granted", props={"platform": platform})


async def revoke_push_transborder_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
) -> None:
    """Отзыв (ст. 9 ч. 2 152-ФЗ + Apple 4.5.4). ПЕРВАЯ revoke-функция в проекте — до неё
    `grant_*` только выдавали, и право отзыва, обещанное в Политике, коду было нечем исполнить.

    Отзыв — это НОВАЯ строка журнала с `push_transborder=false`, а не правка старой:
    `user_consents` append-only и служит доказательством того, что и когда человек разрешал.
    Доставку гасит немедленно — `push_service.notify` читает флаг в момент отправки. Токены при
    этом НЕ удаляем: человек может вернуть согласие обратно, а мёртвая строка без согласия
    ничего не доставляет (и её всё равно снимет мобилка через DELETE /push/register).

    Для категории «Сделки», у которой своего тумблера нет, это единственный законный способ
    выключить пуши — то есть мастер-выключатель, а не «настройка».
    """
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=user.telegram_consent,
                push_transborder=False,
                doc_hash_pp=None,
                platform=platform,
            )
        )
        user.push_transborder_consent = False
        analytics.emit(session, "push_transborder_consent_revoked", props={"platform": platform})
