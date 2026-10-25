"""User contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import UserReportReason
from app.schemas.features import Features


class OnboardingFacts(BaseModel):
    """Слайд 0 онбординга v2 существующим (08-ui-final §2.4): три факта о человеке в SWAP."""

    items: int  # вещей выложено (без отклонённых модерацией)
    points: int  # текущий баланс баллов (Σ журнала)
    deals: int  # завершённых сделок (обе роли)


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
    # B-04: presigned in the endpoint (the column stores an opaque storage key); null = no photo.
    avatar_url: str | None
    bio: str | None
    rating: float
    # B-04: COMPLETED deal count, shown as «N сделок» beside the rating (and <3 → «Новый участник»).
    deals_done: int
    city: str | None
    district: str | None
    # 152-ФЗ post-login consent gate (B-08): consent_required = no consent on file OR a stale
    # version. The mobile ConsentGate keys off this; it's re-read on every /users/me.
    consent_required: bool
    consent_version: str | None
    # Цель 5 (B-13): true once the user granted the try-on body-photo trans-border consent
    # (point-of-use). The mobile try-on flow keys off this — false → show the consent sheet first.
    tryon_consent: bool
    # Волна 5 (2.5): её фото с лицом → коллаж мудборда. None — ещё не решала (экран M10⁰ перед
    # первой сборкой), false — «Без моего фото»; переключатель в «Согласиях» профиля.
    mood_face_consent: bool | None = None
    # Волна 7 (1.4): выключатель «Образ на мне каждое утро» в профиле 2.0.
    daily_on_me_enabled: bool = True
    # Telegram-канал (D-55 PR-B2 / D-65 FR-6): согласие на трансграничную передачу в Telegram.
    # false → перед выдачей link-токена мобилка показывает consent-чекпойнт.
    telegram_consent: bool
    # D-129: доставка пушей через FCM (Google, США) / APNs (Apple, США) разрешена.
    #
    # ⚠️ УСТАРЕВШЕЕ ПОЛЕ (owner 2026-08-31). Отдельного согласия на пуши больше нет — все
    # трансграничные цели сведены в одну галку, — поэтому сюда кладётся `trans_border_consent`
    # (см. `_user_read`), а не одноимённая мёртвая колонка. Оставлено в контракте только ради
    # бандлов 0.1.1, до которых ещё не доехал OTA: они по этому полю решают, показывать ли галку
    # в праймере. Новая мобилка его не читает; убрать, когда 0.1.1 перестанет ходить на прод.
    push_transborder_consent: bool
    # #41: the user's own opt-out state for the public profile (so the settings toggle reflects it).
    public_hidden: bool
    # Баннер «сердечко ≠ заявка» (gates 2026-08-12): false → мобилка показывает обучающий баннер
    # после первого успешного свайпа вправо и репортит POST /users/me/favorite-hint-seen.
    favorite_hint_seen: bool
    # «Корешок» (2026-09-03): true, если человек уже подавал заявку «Хочу забрать» (флаг ставит
    # сервер на первой успешной заявке, эндпоинта нет). false → корешок после свайпа показывает
    # развёрнутую подсказку первого раза, дальше — короткую.
    request_hint_seen: bool
    # D-125: true → показать полноэкранный анонс образа дня и отрепортить
    # POST /users/me/daily-look-promo-seen. Считается сервером целиком: гардероб включён И анонс
    # ещё не показывали И образ дня ни разу не видели И шкаф пуст И аккаунту больше суток
    # (`daily_look_service.promo_due`). Признак «показать сейчас», а не «видел» (в отличие от
    # соседа сверху): условие составное, и почти ни одно слагаемое клиенту неоткуда взять.
    # Один раз за жизнь аккаунта — после отметки навсегда false.
    #
    # Клиенту остаётся ТОЛЬКО момент (передний план, не поверх другого полноэкранного экрана, не
    # в сессию с наградой). Возраст аккаунта переехал сюда 27.08 и заменил собой клиентский
    # счётчик холодных стартов — второго порога на устройстве быть не должно.
    daily_look_promo_due: bool
    # Тумблер «Показывать и вещи с историей» (`include_worn` у GET /items/feed) осмыслен ровно
    # до тех пор, пока сервер действительно держит FAIR вне ленты. Это верно только в
    # legacy-ветке: в колоде (docs/architecture/feed-deck-spec.md §4) FAIR растворён в
    # сортировке, и параметр там принимается и молча игнорируется; при `feed_fair_blend_min = 0`
    # гейта нет вообще. false → мобилка убирает строку тумблера из шторки фильтров и перестаёт
    # считать его активным фильтром (бейдж/полоска/«Сбросить»), НЕ сбрасывая уже выбранное
    # значение: откат флага должен вернуть человеку его прежний выбор, а не пустоту.
    #
    # Поле отвечает на вопрос КЛИЕНТА («мне есть чем тут управлять?») и намеренно не называет
    # алгоритм ленты: какой read-path выбран — не дело клиента и не его контракт.
    # Значение глобально-серверное, но едет именно здесь: /users/me мобилка дёргает на каждом
    # холодном старте, поэтому флип флага доезжает до людей за один перезапуск приложения.
    feed_worn_filter_supported: bool
    # ── D-0.36 / 08-ui-final §1.6: онбординг v2, позиция ленты, разовые подсказки ────────────
    # true → мобилка показывает единый обязательный онбординг (D-0.29) и по завершении шлёт
    # `POST /users/me/onboarding/complete`. Считается сервером: `onboarding_version < 2` И Shop
    # включён (пока `SHOP_FEED_ENABLED` выключен — всегда false, старый онбординг живёт как жил).
    onboarding_required: bool
    # true → слайд 0 «Теперь в SWAP есть магазины» с тремя фактами (`onboarding_facts`).
    # Критерий — возраст аккаунта: `created_at` старше 24 ч в момент чтения профиля. Выбран
    # вместо «есть вещь/сделка/баллы кроме бонуса»: одно сравнение без запросов, и «существующий»
    # здесь означает «пользовался до переворота», а не «успел что-то сделать».
    onboarding_existing: bool
    # true → слайд 5 «Твой город» (D-0.30): в базе нет ни города, ни координат.
    onboarding_needs_city: bool
    onboarding_facts: OnboardingFacts
    # Разовые подсказки (08-ui-final §2.1): тултип переключателя лент при первом открытии Shop и
    # тултип диска «Отдать» при первом входе в Даром. Мобилка репортит показ через
    # `POST /users/me/hints/{shop_switcher|free_disc}/seen`.
    hint_shop_switcher_seen: bool
    hint_free_disc_seen: bool
    # Серверная позиция ленты `main | kids | free` (D-0.3 / D-0.26). `free` у всех до переворота;
    # после онбординга v2 клиент ставит `main` (`PUT /users/me/feed-position`).
    feed_position: str
    # SWAP 2.0 (волна 0, §2.2): тариф и счётчики — только тем, кому 2.0 открыт (флаг или
    # allowlist); остальным `None`. Считает сервер (`services/entitlements_view`).
    features: Features | None = None
    #: SWAP 2.0, волна 1 (§3): мерки и дата рождения — только себе и только когда 2.0 открыт,
    #: иначе `null` (старый клиент их не читает).
    fit: FitRead | None = None
    birth: BirthRead | None = None


FeedPosition = Literal["main", "kids", "free"]


class FeedPositionIn(BaseModel):
    position: FeedPosition


class FeedPositionRead(BaseModel):
    position: FeedPosition


class PublicProfileRead(BaseModel):
    """#41: another participant's public profile — a STRICT whitelist. The audience is wider than
    the D-40 CounterpartyProfile (any authed user by id, not only the current deal partner), so
    152-ФЗ minimisation (ст.5 ч.5) is enforced by OMISSION: no phone, bio, city/district, lat/lon,
    consent flags, ban, or moderator status ever cross this contract. A soft-deleted user surfaces
    name/avatar = null (is_deleted True); rating/deal_count survive (past reputation, not PD)."""

    id: int
    name: str | None
    avatar_url: str | None  # presigned in the endpoint; null when deleted / no photo
    rating: float
    # D-86: сервисный профиль платформы — вещи, собранные на выездном расхламлении. Флаг
    # ПУБЛИЧНЫЙ намеренно: человек должен видеть, с кем имеет дело, до того как договорится о
    # встрече. Скрытую подмену личности завернули legal-гейт (ст. 152.1 ГК, impersonation в
    # правилах App Store) и PM-гейт.
    is_seed: bool = False
    deal_count: int  # COMPLETED deals — same source as CounterpartyProfile
    is_deleted: bool
    items_count: int  # ACTIVE items → drives the profile's empty/non-empty state


class UserUpdate(BaseModel):
    """Partial profile update (B-04). The endpoint keys off `model_fields_set`, so only the
    fields actually sent change (a field set to "" clears it). district = geo-denied fallback,
    server-validated against the supported set; name/bio = profile fields; lat/lon range-clamped
    + geo-consent-gated."""

    district: str | None = None
    lat: float | None = None
    lon: float | None = None
    name: str | None = Field(default=None, max_length=120)
    # 120 cap mirrors User.bio headroom (160) minus margin (UX + 152-ФЗ minimization).
    bio: str | None = Field(default=None, max_length=120)
    # #41: opt out of / back into the public profile (the privacy safeguard toggle).
    public_hidden: bool | None = None


class BlockedUserRead(BaseModel):
    """D-63: one entry of MY block list (GET /users/me/blocked). Minimal by design — just
    enough to recognize who to unblock; avatar_url is presigned in the endpoint."""

    id: int
    name: str | None
    avatar_url: str | None


class UserReportIn(BaseModel):
    """D-63: report a user (POST /users/{id}/report). `note` is capped at 280 (enough context,
    no essays) and REQUIRED for OTHER — enforced in the service (422 note_required)."""

    reason: UserReportReason
    note: str | None = Field(default=None, max_length=280)
    # D-80: якорь на конкретное сообщение чата (жалоба из чата, не с профиля). Модератор
    # открывает транскрипт сразу на нужном кадре, а фото этого сообщения перестаёт отдаваться
    # участникам до вердикта.
    source_message_id: int | None = None


class TryOnConsentIn(BaseModel):
    """Point-of-use Цель 5 consent (B-13/D-37), submitted when the user first taps «Примерить».
    No per-purpose flags — granting this endpoint IS the affirmative act; platform is audit-only."""

    platform: str | None = None  # 'android' | 'ios' | 'web'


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
