"""Контракт «доступна новая версия» (owner 2026-07-30, обе платформы с 2026-08-31)."""

from __future__ import annotations

from pydantic import BaseModel


class AppVersionOut(BaseModel):
    """GET /app/version?platform=android|ios (и legacy GET /app/android-version).

    `latest` — версия последней НАТИВНОЙ сборки ("0.1.1"); клиент сравнивает её со своим
    runtimeVersion. Пустая строка = плашка выключена, это единственный kill-switch.
    `url` — куда вести в магазине; клиент имеет и свой фолбэк на случай пустого поля.

    Форма ответа намеренно та же, что была у `/app/android-version`: между деплоем бэка и
    применением OTA у людей работает старый JS, и одинаковая форма означает, что разъехаться
    может только адрес ручки, но не парсинг.
    """

    latest: str
    url: str
