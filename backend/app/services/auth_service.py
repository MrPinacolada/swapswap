"""Auth domain logic — turn a verified phone into a user (+ one-time signup bonus).

Race-safe under concurrent first-verifies: the user is upserted ON CONFLICT(phone),
and the signup bonus is idempotent (grant_signup_bonus → applied=True only once), both
inside one atomic transaction.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.user import User
from app.services.points_service import atomic, grant_signup_bonus


async def get_or_create_user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    signup_bonus: int,
    consent_version: str,
) -> tuple[int, bool]:
    """Return (user_id, is_new_user). is_new_user is True only on the phone's first-ever
    verification (the only time the SIGNUP_BONUS is actually credited)."""
    async with atomic(sm) as session:
        await session.execute(
            pg_insert(User)
            .values(
                phone=phone,
                consent_given_at=datetime.now(UTC),
                consent_version=consent_version,
            )
            .on_conflict_do_nothing(index_elements=["phone"])
        )
        user_id = await session.scalar(select(User.id).where(User.phone == phone))
        if user_id is None:  # unreachable after the upsert; keeps types honest
            raise AppError("user_create_failed", "Не удалось создать профиль.", 500)
        bonus = await grant_signup_bonus(session, user_id, signup_bonus)
        return user_id, bonus.applied
