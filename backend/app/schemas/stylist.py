"""Контракт Нити — переписки с ИИ-стилистом (SWAP 2.0, волна 4, `18-wave4-spec.md` шаги 1–5).
Источник правды для TS-зеркала `mobile/src/types/stylist.ts`.

Ответ Нити приходит без цен, брендов и ссылок: вещь магазина — плиткой и строкой «где взять»,
переход в магазин — только шторкой с «Реклама» и erid на клиенте (legal 21.10)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StylistAuthor = Literal["user", "nit", "human"]
StylistKind = Literal["text", "look", "chips", "system"]
StylistStatus = Literal["queued", "answering", "done", "failed"]
#: Почему ответа нет (1.3): согласие отозвали, время вышло, сбой у провайдера, Нить недоступна.
StylistFailure = Literal["consent", "timeout", "provider", "unavailable"]
#: Роль вещи в образе (2.4): её, сохранённая, закрывает место из каталога, «к этому образу».
#: `photo` — вещь с фото вопроса (шаг 4): своей картинки у плитки нет, клиент берёт `photo_url`
#: вопроса по `reply_to`; ♥ её в Шкаф не кладёт (для этого чип «Добавить вещь в Шкаф»).
StylistMemberRole = Literal["own", "saved", "fill", "complement", "photo"]
#: Причины «Не очень» на образе Нити (3.3; пятая — решение владельца 21.10).
StylistMehReason = Literal["not_my_style", "not_weather", "too_bold", "other", "too_much_shop"]
#: Причины жалобы на ответ (шаг 5).
StylistReportReason = Literal["body_health", "offensive", "wrong", "ads", "other"]
#: `product` — товар магазина из ленты или карточки (SPEC-0-1, шаг 3, B3): якорь образа без Шкафа.
StylistContextKind = Literal["look", "item", "product"]
#: В ответе ещё и `collage` — первый ответ входа по мудборду (SPEC-3, шаг 14); клиент его не шлёт.
StylistContextReadKind = Literal["look", "item", "product", "collage"]
#: Шаг ответа в `stylist:status` (12а): «Смотрю фото», «Смотрю Шкаф», «Собираю образы», «Подбираю в
#: магазинах».
StylistStep = Literal["look_photo", "look_wardrobe", "build_looks", "pick_shop"]


class StylistContextIn(BaseModel):
    """Вопрос про образ дня или про свою вещь (2.8). Владение проверяет сервер."""

    model_config = ConfigDict(extra="forbid")

    kind: StylistContextKind
    id: int = Field(gt=0)


class StylistSendIn(BaseModel):
    """`POST /stylist/messages`. Ровно одно из `text` и `chip_id`; `client_msg_id` — идемпотентность
    отправки (повтор той же пары не создаёт второй вопрос и не тратит лимит)."""

    model_config = ConfigDict(extra="forbid")

    client_msg_id: str = Field(min_length=8, max_length=36, pattern=r"^[A-Za-z0-9-]+$")
    text: str | None = Field(default=None, min_length=1, max_length=500)
    chip_id: str | None = Field(default=None, min_length=1, max_length=48)
    context: StylistContextIn | None = None
    #: Фото из `POST /stylist/photo` (шаг 4) — живёт 15 минут.
    photo_id: str | None = Field(default=None, max_length=64)


class StylistChipRead(BaseModel):
    """Быстрый вопрос или уточнение: только id из закрытого словаря сервера и подпись."""

    id: str
    label: str


class StylistContextRead(BaseModel):
    kind: StylistContextReadKind
    id: int
    #: «Пальто с поясом», «Про образ на сегодня» — подпись полосы над вопросом.
    label: str


class StylistLookMemberRead(BaseModel):
    slot: str
    role: StylistMemberRole
    wardrobe_item_id: int | None = None
    product_id: int | None = None
    image: str | None = None
    #: Слово вещи: «пальто», «сумка». Без бренда и цены.
    word: str
    #: Вещи уже нет (продана, удалена) — плитка «вещи уже нет».
    gone: bool = False


class StylistLookRead(BaseModel):
    n: int
    members: list[StylistLookMemberRead]
    #: Образ на полке после ♥ (2.4); до ♥ строк `Look` нет.
    look_id: int | None = None
    reaction: Literal["like", "meh"] | None = None
    reasons: list[StylistMehReason] = []
    off_weather: bool = False
    #: Образ «На мне» (SPEC-2, шаг 12): `pending` — рисуется, `ready` — кадр в `on_me_url`;
    #: `None` — раскладка и кнопка.
    on_me: Literal["pending", "ready"] | None = None
    on_me_url: str | None = None


class StylistShopLineRead(BaseModel):
    """«К пальто не хватает сумки · Есть в магазинах-партнёрах ›» — без цены и бренда."""

    text: str
    product_id: int
    look_n: int


class StylistMessageRead(BaseModel):
    id: int
    author: StylistAuthor
    kind: StylistKind
    status: StylistStatus
    text: str | None = None
    created_at: datetime
    #: Ответ: на какой вопрос (1.3).
    reply_to: int | None = None
    context: StylistContextRead | None = None
    photo_url: str | None = None
    #: Фото из вопроса удалено по сроку (30 дней) или очисткой.
    photo_gone: bool = False
    looks: list[StylistLookRead] = []
    shop_line: StylistShopLineRead | None = None
    chips: list[StylistChipRead] = []
    failure: StylistFailure | None = None
    #: Она уже пожаловалась на этот ответ.
    reported: bool = False


class StylistQuotaRead(BaseModel):
    """Живые ответы на период (1.4): `None` — без потолка в интерфейсе (Pro)."""

    left: int | None
    period_end: datetime | None


class StylistThreadRead(BaseModel):
    messages: list[StylistMessageRead]
    #: Есть ли страница раньше (`before_id`).
    has_more: bool
    quota: StylistQuotaRead
    #: «Сервисы за рубежом» включены — иначе вместо поля «Включить» (12н).
    consent: bool
    #: Нить может отвечать (провайдер настроен, выключатель включён).
    available: bool
    #: Быстрые вопросы над полем — первый заход и пустое поле.
    chips: list[StylistChipRead]
    #: Быстрые вопросы входа с контекстом (12з «Сегодня», 12ж своя вещь): по поверхности.
    context_chips: dict[Literal["today", "item"], list[StylistChipRead]] = {}
    #: Нить что-то помнит — строка в шторке «Про Нить».
    memory: bool
    #: Своих вещей в Шкафу нет — приветствие зовёт прислать фото вещи (макет Д6).
    wardrobe_empty: bool = False


class StylistSendRead(BaseModel):
    question: StylistMessageRead
    answer: StylistMessageRead


class StylistMehIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reasons: list[StylistMehReason] = Field(default_factory=list, max_length=5)


class StylistReactionRead(BaseModel):
    """Итог ♥ или «Не очень»: образ ответа с новой реакцией (и `look_id` после ♥)."""

    look: StylistLookRead
    #: Вещи магазина, которые не легли в Шкаф (нет фото) — остаются строкой «где взять».
    not_added: list[int] = []


class StylistReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: StylistReportReason
    comment: str | None = Field(default=None, max_length=300)


class StylistPhotoRead(BaseModel):
    photo_id: str
    expires_at: datetime


# ---- CRM: жалобы на ответы Нити (5.3) -----------------------------------------------------------

StylistReportStatus = Literal["new", "reviewed", "actioned"]


class AdminStylistReportItem(BaseModel):
    """Снимок жалобы: вопрос, ответ и образы словами. Фото вопроса в снимок не входит."""

    id: int
    created_at: datetime
    #: `None` — аккаунт удалён (жалоба живёт свой срок без человека).
    user_id: int | None
    reason: StylistReportReason
    comment: str | None
    question_text: str | None
    answer_text: str | None
    answer_looks: list[dict[str, object]]
    model: str | None
    prompt_v: str | None
    status: StylistReportStatus
    reviewed_by: int | None
    reviewed_at: datetime | None
    note: str | None


class AdminStylistReportList(BaseModel):
    items: list[AdminStylistReportItem]
    total: int


class AdminStylistReportResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: «Разобрано» — посмотрели, править нечего; «Исправлено» — поправили промпт, проверку или
    #: шаблон.
    status: Literal["reviewed", "actioned"]
    note: str | None = Field(default=None, max_length=500)
