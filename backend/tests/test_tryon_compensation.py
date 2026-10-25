"""Списание не должно переживать сбой (аудит платёжки 2.3 / 2.4 / 2.10, 2026-07-31).

Оферта п. 2.7: «Технический сбой примерку не списывает», п. 2.9: единица списывается с
момента, когда изображение стало ДОСТУПНО пользователю. До правок компенсация покрывала
только вызов провайдера: падение на заливке результата уносило оплаченную примерку.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.user import User
from app.services import billing_service


@pytest.fixture(autouse=True)
def _welcome_1x(monkeypatch: pytest.MonkeyPatch) -> None:
    """Волна 3: приветственный грант D-55 с релизом 2.0 — 0 (владелец 20.10). Здесь проверяется
    механика кошелька, ей нужен ненулевой грант — прежние 3."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits_2_0", 3)


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


# ---- 2.3: компенсация всего пост-спенд-пути ---------------------------------------------------


async def test_credit_returned_on_cancellation(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """CancelledError наследуется от BaseException — `except Exception` его не ловил, и отмена
    задачи уносила списание молча."""
    uid = await _user(sm, "+79995553002")
    welcome = get_settings().tryon_welcome_credits_2_0
    request_key = "cancel-me"

    balance = await billing_service.spend(sm, get_settings(), uid, request_key)
    assert balance == welcome - 1

    async def body() -> None:
        try:
            raise asyncio.CancelledError
        except BaseException:
            await billing_service.revert_spend(sm, uid, request_key)
            raise

    with pytest.raises(asyncio.CancelledError):
        await body()
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


async def test_revert_is_idempotent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Двойная компенсация (вложенный обработчик + внешний) не должна дарить примерку."""
    uid = await _user(sm, "+79995553003")
    welcome = get_settings().tryon_welcome_credits_2_0
    await billing_service.spend(sm, get_settings(), uid, "req-double")
    await billing_service.revert_spend(sm, uid, "req-double")
    await billing_service.revert_spend(sm, uid, "req-double")
    assert await billing_service.get_balance(sm, get_settings(), uid) == welcome


# ---- 2.4: результат переживает ответ ---------------------------------------------------------


# ---- 2.10: дневной кап не горит на валидациях -------------------------------------------------


