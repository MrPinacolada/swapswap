"""Контракт онбординга SWAP 2.0 (волна 1, `08-wave1-spec.md` §2). Источник правды для TS-зеркала
`mobile/src/types/onboarding.ts`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.shop import ShopProductCard

TryonStatus = Literal[
    "none", "queued", "rendering", "ready", "partial", "failed", "consent_missing"
]
#: Почему примерки входа нет: грант номера уже потрачен, собрать не из чего, нет своего фото,
#: выключено, суточный потолок.
TryonReason = Literal["grant_used", "no_items", "no_photo", "disabled", "daily_cap"]


class OnboardingDeckCard(ShopProductCard):
    """Карточка колоды входа: та же, что в ленте, плюс чипы «цвет · стиль» под названием (холст
    `QuizSwipe`). Пусто, если о вещи нечего сказать надёжно."""

    tags: list[str] = []


class OnboardingAlternativeItem(BaseModel):
    product_id: int
    photo: str


class OnboardingAlternative(BaseModel):
    """Другое сочетание из отмеченного (7г): подпись «Футболка, брюки, пуховик» и пэкшоты."""

    caption: str
    items: list[OnboardingAlternativeItem]


class OnboardingStatePatch(BaseModel):
    """Переход клиента: колода пройдена (`photo`) или «Потом» на фото (`done`). Остальное пишет
    сервер; `look_id`, счётчики и статусы клиенту недоступны (`extra="forbid"`, security M-6)."""

    model_config = ConfigDict(extra="forbid")

    #: Вход v4 (мудборд теста 4): шаги анкеты вперёд и назад, `boards` (после фото — ставит тройку)
    #: и `nit` (после мудбордов).
    step: Literal["photo", "done", "styles", "about", "limits", "boards", "nit"]
    deck_done: bool | None = None
    photo_skipped: bool | None = None
    #: `photo → boards`: «Нарисовать с моими фото» (`true`) или «без фото» (`false`).
    with_photos: bool | None = None


class OnboardingTryonOut(BaseModel):
    look_id: int | None = None
    status: TryonStatus = "none"
    reason: TryonReason | None = None
    #: Сколько повторов уже было и можно ли попросить ещё (кнопка «Попробовать ещё раз»).
    attempts: int = 0
    can_retry: bool = False
    #: Подпись состава: все вещи из сердец колоды — «Из того, что ты отметила», иначе «Подобрано».
    all_hearted: bool = True
    #: Названия вещей образа «от тела наружу» — подпись «Свитер, прямые джинсы, пальто».
    titles: list[str] = Field(default_factory=list)
    result_url: str | None = None
    video_status: str | None = None
    video_url: str | None = None


class OnboardingStateOut(BaseModel):
    required: bool
    step: Literal[
        "deck", "photo", "wait", "reveal", "done", "styles", "about", "limits", "boards", "nit"
    ]
    #: Версия входа: 4 — мудборд теста 4, только клиенту, который о ней спросил.
    flow: int = 2
    #: Вход v4: ответ Нити по мудбордам (читается из треда), сборка тройки и исход первого образа
    #: (`started` | `grant_used` | `daily_cap` | `no_figure` | `failed`).
    answer_id: int | None = None
    build_id: int | None = None
    first_look: str | None = None
    #: Тройку входа поставить не удалось (`mood_unavailable`, `mood_gen_limit`, `disabled`, …):
    #: экран мудбордов сразу «Не получилось», Нить отвечает по анкете.
    build_error: str | None = None
    deck_done: bool
    photo_skipped: bool
    #: Сколько карточек колоды отмечено сердцем.
    hearts: int
    #: Своё фото тела выбрано — булево, без ключа и ссылки (security M-6).
    has_body_photo: bool
    city: str | None
    fit_done: bool
    birth_done: bool
    started_at: str | None
    tryon: OnboardingTryonOut | None
    #: Через сколько опросить снова; `None` — опрашивать нечего (статус конечный).
    poll_after_ms: int | None


class PhotoCheckOut(BaseModel):
    ok: bool
    reasons: list[str] = Field(default_factory=list)
    boxes: list[dict[str, float]] = Field(default_factory=list)
    check: Literal["done", "skipped"] = "done"
    #: Одноразовый тикет «Всё равно использовать» (10 минут); есть только вместе с `allow_anyway`.
    check_id: str | None = None
    allow_anyway: bool = False


class PhotoAcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str = Field(min_length=8, max_length=64)


class PhotoMarksIn(BaseModel):
    """Отметки экрана «Твоё фото» (SPEC-3, шаг 13; юр-гейт 17.11): раздельные согласия, обе
    необязательны. `tryon` — примерять образы на её фото (fashn), `face` — её лицо на коллаже
    (Higgsfield, коллаж смотрит Anthropic)."""

    model_config = ConfigDict(extra="forbid")

    tryon: bool
    face: bool
    platform: Literal["android", "ios"] | None = None
