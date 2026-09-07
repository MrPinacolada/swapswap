"""D-139 (draft): хеш пароля именной учётки CRM (security 05 §2, R-11…R-14, R-18).

Криптографию OpenSSL не проверяем — проверяем то, что можем сломать сами: формат строки,
парсинг вместо предположения, поведение на мусоре, политику и то, что scrypt уезжает из
event loop.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.core import security
from app.core.security import (
    PASSWORD_MAX_LEN,
    PASSWORD_MIN_LEN,
    check_password_policy,
    dummy_hash,
    hash_password,
    hash_password_async,
    needs_rehash,
    verify_password,
    verify_password_async,
)

_PW = "correct horse battery staple"


def test_round_trip_and_format() -> None:
    stored = hash_password(_PW)
    assert stored.startswith("scrypt$ln=15,r=8,p=3$")
    assert stored.count("$") == 3
    assert verify_password(_PW, stored)
    assert not verify_password(_PW + "x", stored)


def test_two_hashes_of_same_password_differ() -> None:
    """Соль случайная — иначе утечка БД выдаёт одинаковые пароли одинаковыми строками."""
    assert hash_password(_PW) != hash_password(_PW)


@pytest.mark.parametrize(
    "stored",
    [
        None,
        "",
        "plain",
        "scrypt$ln=15,r=8,p=3$notb64!!$x",
        "scrypt$ln=15,r=8,p=3$",
        "bcrypt$2b$12$abc",
        # Параметры, которые заставили бы выделить гигабайты: отвергаются парсером, не OOM.
        "scrypt$ln=30,r=8,p=3$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    ],
)
def test_garbage_stored_string_is_false_not_exception(stored: str | None) -> None:
    assert verify_password(_PW, stored) is False


def test_stored_params_are_parsed_not_assumed() -> None:
    """R-12: строка с другими параметрами проверяется по НЕЙ; R-13: она же помечается к
    перехешированию, раз параметры ниже текущих."""
    import base64
    import hashlib
    import os

    salt = os.urandom(16)
    dk = hashlib.scrypt(_PW.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32, maxmem=64 * 2**20)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    legacy = f"scrypt$ln=14,r=8,p=1${b64(salt)}${b64(dk)}"
    assert verify_password(_PW, legacy)
    assert needs_rehash(legacy) is True
    assert needs_rehash(hash_password(_PW)) is False
    assert needs_rehash("garbage") is True


def test_nfkc_normalization() -> None:
    """R-14: один пароль с разных раскладок/ОС — одни байты. «ﬁ» (лигатура) == «fi»."""
    stored = hash_password("ﬁne password 12345")
    assert verify_password("fine password 12345", stored)


def test_dummy_hash_is_valid_and_stable() -> None:
    """R-18: dummy — настоящая строка текущего формата (иначе `verify` на ней вернул бы False
    мгновенно, без scrypt, и время ответа снова стало бы оракулом), одна на процесс."""
    d = dummy_hash()
    assert d.startswith("scrypt$ln=15,r=8,p=3$")
    assert dummy_hash() == d
    assert needs_rehash(d) is False


# ---- Политика ------------------------------------------------------------------------------


def test_policy_length_bounds() -> None:
    with pytest.raises(ValueError, match="короче"):
        check_password_policy("a" * (PASSWORD_MIN_LEN - 1), login="x", display_name="y")
    with pytest.raises(ValueError, match="длиннее"):
        check_password_policy("a" * (PASSWORD_MAX_LEN + 1), login="x", display_name="y")
    assert check_password_policy("a" * PASSWORD_MIN_LEN, login="x", display_name="y")


def test_policy_rejects_login_and_display_name() -> None:
    with pytest.raises(ValueError, match="логин"):
        check_password_policy("MyAnyaPassword1", login="anya", display_name="Аня")
    with pytest.raises(ValueError, match="именем"):
        check_password_policy("Анна Петровна", login="anna", display_name="анна петровна")
    # Без композиционных правил (NIST 800-63B): только буквы — ок.
    assert check_password_policy("just lowercase words", login="anna", display_name="Анна")


def test_policy_error_does_not_echo_password() -> None:
    secret = "sUp3r-secret-value-here"
    with pytest.raises(ValueError) as exc:
        check_password_policy(secret, login="secret-value", display_name="x")
    assert secret not in str(exc.value)


# ---- R-11: scrypt вне event loop, под семафором ----------------------------------------------


async def test_async_wrappers_use_to_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = asyncio.to_thread

    async def spy(fn: Any, /, *args: Any, **kwargs: Any) -> Any:
        calls.append(fn.__name__)
        return await real(fn, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", spy)
    stored = await hash_password_async(_PW)
    assert await verify_password_async(_PW, stored)
    assert calls == ["hash_password", "verify_password"]


async def test_concurrency_is_bounded_and_loop_stays_free() -> None:
    """20 проверок разом: одновременно в работе не больше SCRYPT_CONCURRENCY, а event loop
    тем временем крутится (таймер-«сердцебиение» не отстаёт больше чем на долю секунды)."""
    stored = hash_password(_PW)
    in_flight = 0
    peak = 0
    real_verify = security.verify_password

    def counting(pw: str, st: str | None) -> bool:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            return real_verify(pw, st)
        finally:
            in_flight -= 1

    async def heartbeat(stop: asyncio.Event) -> float:
        worst = 0.0
        while not stop.is_set():
            t = time.perf_counter()
            await asyncio.sleep(0.01)
            worst = max(worst, time.perf_counter() - t - 0.01)
        return worst

    stop = asyncio.Event()
    hb = asyncio.create_task(heartbeat(stop))
    # Подменяем СИНХРОННУЮ функцию, которую обёртка отдаёт в to_thread.
    security.verify_password = counting  # type: ignore[assignment]
    try:
        results = await asyncio.gather(*(verify_password_async("wrong", stored) for _ in range(20)))
    finally:
        security.verify_password = real_verify  # type: ignore[assignment]
        stop.set()
    worst_lag = await hb
    assert results == [False] * 20
    assert peak <= security.SCRYPT_CONCURRENCY
    # 20 × ~150 мс на 4 потока ≈ 0.75 с работы; loop при этом не должен «зависать» на сотни мс.
    # Порог ×4 от локального (0.25 с) — против флапов на CI (ревью 14 N-10): синхронный scrypt
    # в loop'е дал бы лаг в секунды, а не в доли.
    assert worst_lag < 1.0, f"event loop lagged {worst_lag:.3f}s"
