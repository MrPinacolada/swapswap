"""User contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.features import Features


class FitRead(BaseModel):
    """Мерки (ПД): форма фигуры (`fit_service.FIGURES` или `unknown`), рост, коды шкалы D-52."""

    figure: str | None = None
    height_cm: int | None = None
    size_top: str | None = None
    size_bottom: str | None = None
    size_shoe: str | None = None


SignKey = Literal[
    "aries",
    "taurus",
    "gemini",
    "cancer",
    "leo",
    "virgo",
    "libra",
    "scorpio",
    "sagittarius",
    "capricorn",
    "aquarius",
    "pisces",
]


class BirthRead(BaseModel):
    """Дата рождения (ПД) и знаки. Год необязателен; знак без даты — «Знаю знак».

    Дата отдаётся только ей самой (экран «Изменить дату»); в карте знака её нет. Венера на
    границе (`14-wave3-spec.md` 1.3): `venus_sign` пуст, пока она не выбрала из `venus_candidates`.
    """

    day: int | None = None
    month: int | None = None
    year: int | None = None
    sun_sign: str | None = None
    venus_sign: str | None = None
    venus_candidates: list[str] | None = None
    #: `date` — по дате, `sign` — знак выбран руками, `None` — знака нет.
    source: Literal["date", "sign"] | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    phone: str
    name: str | None
    city: str | None
    district: str | None
    # 152-ФЗ post-login consent gate (B-08): consent_required = no consent on file OR a stale
    # version. The mobile ConsentGate keys off this; it's re-read on every /users/me.
    consent_required: bool
    consent_version: str | None
    # Цель 5 (B-13): согласие на фото тела для примерки (point-of-use).
    tryon_consent: bool
    # Волна 5 (2.5): её фото с лицом → коллаж мудборда. None — ещё не решала (экран M10⁰ перед
    # первой сборкой), false — «Без моего фото»; переключатель в «Согласиях» профиля.
    mood_face_consent: bool | None = None
    # Волна 7 (1.4): выключатель «Образ на мне каждое утро» в профиле 2.0.
    daily_on_me_enabled: bool = True
    # Telegram-канал (D-55 PR-B2 / D-65 FR-6): согласие на трансграничную передачу в Telegram.
    # false → перед выдачей link-токена мобилка показывает consent-чекпойнт.
    telegram_consent: bool
    # Аккаунт старше суток в момент чтения профиля; `false` — новый (запасной показ образа из
    # канала для новой пользовательницы).
    onboarding_existing: bool
    # SWAP 2.0 (волна 0, §2.2): тариф и счётчики (`services/entitlements_view`).
    features: Features | None = None
    #: SWAP 2.0, волна 1 (§3): мерки и дата рождения — только себе.
    fit: FitRead | None = None
    birth: BirthRead | None = None


class UserUpdate(BaseModel):
    """Partial profile update (B-04). The endpoint keys off `model_fields_set`, so only the
    fields actually sent change (a field set to "" clears it). district = geo-denied fallback,
    server-validated against the supported set; lat/lon range-clamped + geo-consent-gated."""

    district: str | None = None
    lat: float | None = None
    lon: float | None = None
    name: str | None = Field(default=None, max_length=120)


class TransBorderConsentIn(BaseModel):
    """Точечное согласие Цели 4 (фото вещи → зарубежный модератор), выдаётся в момент отказа на
    публикации/примерке. Флагов нет — сам вызов и есть утвердительное действие; platform — аудит."""

    platform: str | None = None  # 'android' | 'ios' | 'web'


def normalize_consent_platform(value: str | None) -> str | None:
    """`platform` в журнале согласий — колонка String(20), и это поле АУДИТА, а не логики.

    Длинная строка отсюда доезжала до БД и превращалась в 500. На выдаче согласия это просто
    неудобно, на ОТЗЫВЕ (ст. 9 ч. 2 152-ФЗ) — дорого: человек видит ошибку и думает, что отозвал,
    а флаг остался. Поэтому не отвергаем, а нормализуем: незнакомое значение = «платформа не
    указана», отзыв всё равно записывается."""
    if value is None:
        return None
    v = value.strip().lower()
    return v if v in {"android", "ios", "web"} else None


class TelegramConsentIn(BaseModel):
    """Point-of-use согласие на Telegram-канал (D-55 PR-B2 / D-65 FR-6), сабмитится с
    consent-чекпойнта перед подключением бота. Грант эндпоинта = утвердительное действие."""

    platform: str | None = None  # 'android' | 'ios' | 'web'

    @field_validator("platform")
    @classmethod
    def _platform(cls, v: str | None) -> str | None:
        return normalize_consent_platform(v)


class ConsentsOut(BaseModel):
    """Волна 7 (1.2): состояние согласий по целям для «Данных и приватности». `tryon_photo` — не
    цель, а «есть её фото» (переключатель «Примерка на моём фото», владелец 23.10)."""

    trans_border: bool
    geo: bool
    telegram: bool
    mood_face: bool
    tryon_photo: bool


class ConsentChangeIn(BaseModel):
    """Тело `PUT /users/me/consents/{purpose}`: сам вызов — утвердительное действие; `platform` —
    аудит, нормализуется (незнакомое — «не указана»), а не отвергается: отзыв обязан записаться."""

    model_config = ConfigDict(extra="forbid")

    platform: str | None = None

    @field_validator("platform")
    @classmethod
    def _platform(cls, v: str | None) -> str | None:
        return normalize_consent_platform(v)


class PrefsIn(BaseModel):
    """Волна 7 (1.4): настройки профиля. Пока одна — выключатель «Образ на мне каждое утро»."""

    model_config = ConfigDict(extra="forbid")

    daily_on_me_enabled: bool


# `PushConsentIn` удалена вместе с `POST/DELETE /users/me/push-consent` (owner 2026-08-31, D-129):
# отдельного согласия на доставку уведомлений больше нет, его роль играет `TransBorderConsentIn`.


class TgLinkTokenOut(BaseModel):
    """Ответ POST /users/me/telegram-link-token: одноразовый deep-link в бота (TTL 10 мин)."""

    deep_link: str


class TgLinkStatusOut(BaseModel):
    """GET /users/me/telegram-link: привязан ли Telegram (для строки в профиле).

    Два независимых флага, потому что после входа через бота (D-73) привязка появляется
    автоматически, а согласие на уведомления — нет: linked=true при notifications_enabled=false
    означает «чат знаем, писать не имеем права».
    """

    linked: bool
    notifications_enabled: bool = False


class ConsentIn(BaseModel):
    """152-ФЗ consent submitted AFTER login via POST /users/me/consent (B-08). age18 + tos are
    required-to-proceed; geo_pd / trans_border are optional (limited functionality, not a block).
    phone_pd is audit-only now (phone runs on contract basis ст.6 ч.1 п.5, not consent)."""

    version: str
    phone_pd: bool
    geo_pd: bool
    trans_border: bool
    age18: bool
    tos: bool
    platform: str | None = None  # 'android' | 'ios' | 'web'
    #: Мудборд v4 (D-197): галка ПД экрана «Мы обновили приложение» включает и эти цели.
    #: Не прислали (0.1.x) — сервер их не трогает.
    tryon: bool = False
    mood_face: bool = False
