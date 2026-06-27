"""Auth domain logic — turn a verified phone into a user (+ one-time signup bonus +
explicit 152-ФЗ consent capture, D-28).

Race-safe under concurrent first-verifies: the user is upserted ON CONFLICT(phone), the
signup bonus is idempotent (grant_signup_bonus → applied=True only once), and the consent
audit row + denormalized snapshot are written, all inside one atomic transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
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
    consent: ConsentCapture,
) -> tuple[int, bool]:
    """Return (user_id, is_new_user). is_new_user is True only on the phone's first-ever
    verification (the only time the SIGNUP_BONUS is actually credited). Writes the consent
    audit row (append-only) and refreshes the denormalized snapshot for new AND existing
    users (re-consent on version bump updates it)."""
    now = datetime.now(UTC)
    async with atomic(sm) as session:
        await session.execute(
            pg_insert(User)
            .values(
                phone=phone,
                consent_given_at=now,
                consent_version=consent.version,
                trans_border_consent=consent.trans_border,
            )
            .on_conflict_do_nothing(index_elements=["phone"])
        )
        user_id = await session.scalar(select(User.id).where(User.phone == phone))
        if user_id is None:  # unreachable after the upsert; keeps types honest
            raise AppError("user_create_failed", "Не удалось создать профиль.", 500)
        # Refresh the snapshot for an existing user (re-consent / version bump, D-28).
        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                consent_given_at=now,
                consent_version=consent.version,
                trans_border_consent=consent.trans_border,
            )
        )
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=consent.version,
                phone_pd=consent.phone_pd,
                geo_pd=consent.geo_pd,
                trans_border=consent.trans_border,
                age18=consent.age18,
                tos=consent.tos,
                doc_hash_pp=consent.doc_hash_pp,
                doc_hash_tos=consent.doc_hash_tos,
                platform=consent.platform,
            )
        )
        bonus = await grant_signup_bonus(session, user_id, signup_bonus)
        analytics.emit(session, "sms_verified", props={"is_new_user": bonus.applied})
        return user_id, bonus.applied
