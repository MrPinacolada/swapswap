"""Auth → user: signup bonus credited exactly once per phone (D-01); consent captured (D-28)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.models.user_consent import UserConsent
from app.services.auth_service import ConsentCapture, get_or_create_user
from app.services.points_service import get_balance


def _consent(
    *, version: str = "1.0", trans_border: bool = True, geo: bool = True
) -> ConsentCapture:
    return ConsentCapture(
        version=version,
        phone_pd=True,
        geo_pd=geo,
        trans_border=trans_border,
        age18=True,
        tos=True,
        platform="android",
        doc_hash_pp="a" * 64,
        doc_hash_tos="b" * 64,
    )


async def test_first_verify_creates_user_and_grants_bonus(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, is_new = await get_or_create_user(
        sm, "+79990000001", signup_bonus=9, consent=_consent()
    )
    assert is_new
    async with sm() as s:
        assert await get_balance(s, uid) == 9
        # Consent audit row written, denormalized snapshot set (D-28).
        rows = (await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all()
        assert len(rows) == 1 and rows[0].trans_border is True and rows[0].consent_version == "1.0"
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is True


async def test_repeat_verify_no_double_bonus(sm: async_sessionmaker[AsyncSession]) -> None:
    uid1, new1 = await get_or_create_user(sm, "+79990000002", signup_bonus=9, consent=_consent())
    uid2, new2 = await get_or_create_user(sm, "+79990000002", signup_bonus=9, consent=_consent())
    assert new1 and not new2
    assert uid1 == uid2
    async with sm() as s:
        assert await get_balance(s, uid1) == 9  # still 9 — bonus granted once
        # Append-only: each verify writes a fresh audit row (re-consent history, D-28).
        count = await s.scalar(
            select(func.count()).select_from(UserConsent).where(UserConsent.user_id == uid1)
        )
        assert count == 2


async def test_reconsent_updates_snapshot(sm: async_sessionmaker[AsyncSession]) -> None:
    uid, _ = await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent=_consent(trans_border=False)
    )
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is False
    # Re-verify granting trans-border now → snapshot flips True.
    await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent=_consent(trans_border=True)
    )
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is True
