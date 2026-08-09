"""D-86: контракт CRM для посевных («сервисных») аккаунтов.

Заводит их только модератор. Всё остальное — имя, био, аватар, точка на карте — правится потом
ОБЫЧНЫМИ пользовательскими ручками через seed-токен: там уже живут склонение имени в падежи,
валидация города и конвейер картинок с EXIF-strip. Дублировать это в админке значит однажды
получить «Написать Марина» вместо «Марине» и разъехавшуюся обработку фото.
"""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

# Слаг уходит в `phone` как `seed:{slug}` — он обязан оставаться непарсимым как телефон и
# читаемым в логах. Латиница/цифры/дефис: кириллица тут не нужна, а пробелы ломают грепы.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
# Хотя бы одна буква обязательна. Аккаунт цифровой слаг не отдал бы (в базе лежит
# `seed:79991234567`, а вход ищет нормализованный `+79991234567` — это разные строки), но слаг,
# неотличимый от номера, однажды будет принят за телефон человеком: в логе, в выгрузке, в
# наспех написанном запросе. Дешевле запретить сейчас, чем разбираться потом.
_HAS_LETTER = re.compile(r"[a-z]")


class SeedAccountCreate(BaseModel):
    """Минимум, без которого посевной аккаунт не сможет опубликовать вещь.

    `city` обязателен, потому что валидатор гео-пина в `POST /items` требует, чтобы точка вещи
    попадала в город владельца — без города первая же публикация упрётся в 422.
    """

    slug: str = Field(min_length=3, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=80)
    bio: str | None = Field(default=None, max_length=120)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        v = v.strip().lower()
        if not _SLUG_RE.match(v) or not _HAS_LETTER.search(v):
            raise ValueError(
                "Слаг: латиница, цифры и дефис, минимум одна буква, "
                "начинается и кончается буквой или цифрой."
            )
        return v

    @field_validator("name", "bio")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return v.strip() or None if v is not None else None


class SeedTokenOut(BaseModel):
    """Доступ к посевному аккаунту для CRM. Refresh нет намеренно: долгоживущего секрета к
    чужому аккаунту в localStorage админки быть не должно, а перевыпуск — один запрос."""

    access_token: str
    expires_in: int


class SeedAccountItem(BaseModel):
    """Строка списка в CRM. Счётчики нужны, чтобы пауза и удаление были осознанными: удалять
    аккаунт с живой сделкой нельзя, и это должно быть видно ДО нажатия, а не в тексте ошибки."""

    id: int
    slug: str
    name: str | None
    bio: str | None
    avatar_url: str | None
    city: str | None
    district: str | None
    lat: float | None
    lon: float | None
    rating: float
    disabled_at: datetime | None
    created_at: datetime
    items_active: int
    items_total: int
    deals_live: int
    deals_done: int
