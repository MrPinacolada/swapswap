"""Invariant #1 — balance = SUM(ledger), enforced atomically. The blocker-gated core."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import PointsTxType
from app.models.user import User
from app.services.points_service import (
    InsufficientPoints,
    apply_ledger_entry,
    atomic,
    get_balance,
    grant_signup_bonus,
)


async def _new_user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def test_signup_bonus_issued_once(sm: async_sessionmaker[AsyncSession]) -> None:
    uid = await _new_user(sm, "+70000000001")
    async with atomic(sm) as s:
        first = await grant_signup_bonus(s, uid, 9)
    assert first.applied and first.balance == 9
    # replay is a no-op — never double-credits
    async with atomic(sm) as s:
        again = await grant_signup_bonus(s, uid, 9)
    assert not again.applied and again.balance == 9
    async with sm() as s:
        assert await get_balance(s, uid) == 9


async def test_concurrent_hold_prevents_negative_balance(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    price = 7
    uid = await _new_user(sm, "+70000000002")
    async with atomic(sm) as s:
        await grant_signup_bonus(s, uid, price)  # balance = 7 → affords exactly one HOLD

    async def hold(i: int) -> bool:
        try:
            async with atomic(sm) as s:
                await apply_ledger_entry(
                    s,
                    user_id=uid,
                    tx_type=PointsTxType.HOLD,
                    amount=-price,
                    idempotency_key=f"hold:{i}",
                )
            return True
        except InsufficientPoints:
            return False

    results = await asyncio.gather(*[hold(i) for i in range(10)])
    assert sum(results) == 1  # ten parallel swipes, exactly one holds
    async with sm() as s:
        assert await get_balance(s, uid) == 0  # never went negative


async def test_hold_rejected_when_insufficient(sm: async_sessionmaker[AsyncSession]) -> None:
    uid = await _new_user(sm, "+70000000003")
    async with atomic(sm) as s:
        await grant_signup_bonus(s, uid, 9)
    with pytest.raises(InsufficientPoints) as exc:
        async with atomic(sm) as s:
            await apply_ledger_entry(
                s,
                user_id=uid,
                tx_type=PointsTxType.HOLD,
                amount=-20,
                idempotency_key="hold:big",
            )
    assert exc.value.status_code == 422  # D-07: balance-rule violation surfaces as 422
    async with sm() as s:
        assert await get_balance(s, uid) == 9  # untouched on rejection


async def test_balance_is_sum_of_ledger(sm: async_sessionmaker[AsyncSession]) -> None:
    uid = await _new_user(sm, "+70000000004")
    async with atomic(sm) as s:
        await grant_signup_bonus(s, uid, 9)
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=uid, tx_type=PointsTxType.HOLD, amount=-6, idempotency_key="hold:x"
        )
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s, user_id=uid, tx_type=PointsTxType.RELEASE, amount=6, idempotency_key="release:x"
        )
    async with sm() as s:
        assert await get_balance(s, uid) == 9  # 9 − 6 + 6, balance is exactly Σ ledger
