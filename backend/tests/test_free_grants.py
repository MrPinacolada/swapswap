"""SWAP 2.0, волна 0 (§3.5): бесплатное 2.0 — один раз на НОМЕР, а не на аккаунт.

Перерегистрация после удаления и 30-дневной псевдонимизации даёт новый `user_id`; маркер по HMAC
номера её переживает, и вторую «новенькую» за ≈ 120 ₽ номер не получает.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.services import free_grants


@pytest.fixture
def salted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "phone_hash_salt", "test-salt-for-free-grants")


async def test_grant_is_once_per_phone_across_accounts(
    sm: async_sessionmaker, salted: None
) -> None:
    s = get_settings()
    async with sm() as session, session.begin():
        assert await free_grants.claim(session, s, phone="+79990001111", kind="openings")
    # Тот же номер, новый аккаунт после удаления — гранта больше нет.
    async with sm() as session, session.begin():
        assert not await free_grants.claim(session, s, phone="+79990001111", kind="openings")
        # Другой вид гранта тот же номер получает.
        assert await free_grants.claim(session, s, phone="+79990001111", kind="tryon")
    async with sm() as session:
        assert await free_grants.was_granted(session, s, phone="+79990001111", kind="tryon")
        assert not await free_grants.was_granted(session, s, phone="+79990002222", kind="tryon")


def test_marker_is_not_the_phone_and_needs_the_salt(salted: None) -> None:
    s = get_settings()
    marker = free_grants.phone_marker("+79990001111", s)
    assert marker is not None and "7999" not in marker and len(marker) == 64


async def test_without_salt_the_marker_is_off(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "phone_hash_salt", "")
    async with sm() as session, session.begin():
        for _ in range(2):
            assert await free_grants.claim(
                session, get_settings(), phone="+79990003333", kind="mood"
            )
