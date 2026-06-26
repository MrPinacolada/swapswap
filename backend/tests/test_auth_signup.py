"""Auth → user: signup bonus credited exactly once per phone (D-01)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.auth_service import get_or_create_user
from app.services.points_service import get_balance


async def test_first_verify_creates_user_and_grants_bonus(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, is_new = await get_or_create_user(
        sm, "+79990000001", signup_bonus=9, consent_version="1.0"
    )
    assert is_new
    async with sm() as s:
        assert await get_balance(s, uid) == 9


async def test_repeat_verify_no_double_bonus(sm: async_sessionmaker[AsyncSession]) -> None:
    uid1, new1 = await get_or_create_user(sm, "+79990000002", signup_bonus=9, consent_version="1.0")
    uid2, new2 = await get_or_create_user(sm, "+79990000002", signup_bonus=9, consent_version="1.0")
    assert new1 and not new2
    assert uid1 == uid2
    async with sm() as s:
        assert await get_balance(s, uid1) == 9  # still 9 — bonus granted once
