"""Auth → user: signup bonus credited once per phone (D-01); consent_required signal (B-08);
post-login consent capture writes the audit row + denormalized snapshot (D-28a)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.models.user_consent import UserConsent
from app.services.auth_service import ConsentCapture, get_or_create_user, submit_consent
from app.services.points_service import get_balance


def _capture(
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


async def test_first_verify_creates_user_grants_bonus_flags_consent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, is_new, consent_required = await get_or_create_user(
        sm, "+79990000001", signup_bonus=9, consent_version="1.0"
    )
    assert is_new and consent_required  # new user → consent required, none captured at verify
    async with sm() as s:
        assert await get_balance(s, uid) == 9
        # verify captures NO consent anymore (B-08): the audit table stays empty until submit.
        rows = (await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all()
        assert len(rows) == 0
        user = await s.get(User, uid)
        assert user is not None and user.consent_given_at is None


async def test_repeat_verify_no_double_bonus(sm: async_sessionmaker[AsyncSession]) -> None:
    uid1, new1, _ = await get_or_create_user(
        sm, "+79990000002", signup_bonus=9, consent_version="1.0"
    )
    uid2, new2, _ = await get_or_create_user(
        sm, "+79990000002", signup_bonus=9, consent_version="1.0"
    )
    assert new1 and not new2 and uid1 == uid2
    async with sm() as s:
        assert await get_balance(s, uid1) == 9  # still 9 — bonus granted once


async def test_consent_required_clears_after_submit(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, _, req_before = await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent_version="1.0"
    )
    assert req_before is True
    await submit_consent(sm, user_id=uid, capture=_capture())
    # Same version after capture → a subsequent login no longer flags consent_required.
    _, _, req_after = await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent_version="1.0"
    )
    assert req_after is False
    async with sm() as s:
        rows = (await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all()
        assert len(rows) == 1 and rows[0].trans_border is True and rows[0].consent_version == "1.0"
        user = await s.get(User, uid)
        assert user is not None
        assert user.trans_border_consent is True and user.consent_version == "1.0"


async def test_submit_consent_appends_and_updates_snapshot(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, _, _ = await get_or_create_user(
        sm, "+79990000004", signup_bonus=9, consent_version="1.0"
    )
    await submit_consent(sm, user_id=uid, capture=_capture(trans_border=False, geo=False))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is False and user.geo_consent is False
    # Re-submit granting geo + trans-border later → snapshot flips, second audit row appended.
    await submit_consent(sm, user_id=uid, capture=_capture(trans_border=True, geo=True))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is True and user.geo_consent is True
        count = await s.scalar(
            select(func.count()).select_from(UserConsent).where(UserConsent.user_id == uid)
        )
        assert count == 2
