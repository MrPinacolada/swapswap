"""Флаги SWAP 2.0 (docs/research/new-accent-2026-10-13/07-wave0-spec.md §1.1).

Одно место, где решается «кому открыт новый акцент». Ручки зовут его через
`api.deps.require_new_accent_enabled`, кроны 2.0 — напрямую: правило обязано быть одним, иначе
человек из allowlist увидит экран, а крон ему ничего не нарисует (или наоборот — нарисует за
деньги тому, кому экран закрыт).
"""

from __future__ import annotations

from app.core.config import Settings


def new_accent_open(settings: Settings, *, user_id: int, phone: str | None) -> bool:
    """Открыт ли 2.0 этому человеку.

    Флаг включён — всем. Выключен — только id из `NEW_ACCENT_USER_IDS` и, пока идёт ревью сборки
    2.0 (`NEW_ACCENT_DEMO_ENABLED`), демо-логину сторов. Номер демо-логина сравнивается так же,
    как в `sms_service` при выдаче его фиксированного кода, — в нормализованном виде.
    """
    if settings.new_accent_enabled or user_id in settings.new_accent_user_id_set:
        return True
    return bool(
        settings.new_accent_demo_enabled
        and settings.demo_login_phone
        and phone == settings.demo_login_phone
    )
