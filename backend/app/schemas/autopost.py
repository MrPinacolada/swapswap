"""Контракт автопостинга (спека tg-autopost §11): источник правды для CRM, приложения, лендинга."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import DealSettledBy
from app.schemas.shop import ShopProductCard

KindLit = Literal["daily_look", "deal_done"]
PackshotStatusLit = Literal["none", "pending", "done", "failed"]
StatusLit = Literal[
    "draft", "approved", "publishing", "published", "failed", "rejected", "expired", "removed"
]


# ── CRM: плейсхолдеры и шаблоны ────────────────────────────────────────────────────────────────


class PlaceholderOut(BaseModel):
    name: str
    label: str
    description: str
    required: bool
    example: str


class TextTemplateOut(BaseModel):
    id: int
    kind: KindLit
    name: str
    body: str
    is_active: bool
    archived_at: datetime | None
    placeholders: list[str]
    updated_at: datetime
    #: Имя модератора, правившего последним (или null).
    updated_by: str | None


class TextTemplateCreateIn(BaseModel):
    kind: KindLit
    name: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    is_active: bool = True


class TextTemplatePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, min_length=1, max_length=4000)
    is_active: bool | None = None
    archived: bool | None = None


class TextPreviewIn(BaseModel):
    kind: KindLit
    body: str = Field(max_length=4000)


class TextPreviewOut(BaseModel):
    text: str
    length: int
    warnings: list[str]


class CreativeTemplateOut(BaseModel):
    id: int
    kind: KindLit
    key: str
    png_url: str
    layouts: list[int]
    is_active: bool


# ── CRM: посты ─────────────────────────────────────────────────────────────────────────────────


class PostLookMemberAdmin(BaseModel):
    product_id: int
    title: str | None
    store_name: str | None
    photo_url: str | None
    #: Путь в CRM (относительный). Отдельной страницы товара в CRM нет — ведёт в раздел
    #: магазинов с id магазина и товара в query.
    admin_url: str | None
    #: §12.1: пэкшот вещи. `none` — не делали; `pending` — в работе у воркера; `failed` — не
    #: вышел (причина в `packshot_error`), можно «Пэкшотить заново».
    packshot_status: PackshotStatusLit = "none"
    packshot_url: str | None = None
    packshot_error: str | None = None


class PostLookStylistAdmin(BaseModel):
    """§13.8: кто собрал образ. `ok` — Opus (бейдж «Стилист: Opus»), иначе — подборщик по
    правилам; `why` — фраза модели для модератора, почему вещи вместе."""

    ok: bool
    why: str | None = None


class PostLookAdmin(BaseModel):
    members: list[PostLookMemberAdmin]
    #: None у постов, собранных до §13 (в `data` нет `stylist`).
    stylist: PostLookStylistAdmin | None = None


class PostDealAdmin(BaseModel):
    id: int
    city: str | None
    category: str | None
    settled_by: DealSettledBy | None
    settled_at: datetime | None


class PostFlags(BaseModel):
    account_deleted: bool = False


class PostOut(BaseModel):
    id: int
    kind: KindLit
    status: StatusLit
    text: str
    image_url: str | None
    data: dict[str, Any]
    for_date: date | None
    deal_id: int | None
    post_look_public_id: str | None
    text_template_id: int | None
    creative_template_id: int | None
    version: int
    scheduled_for: datetime | None
    published_at: datetime | None
    tg_message_url: str | None
    fail_reason: str | None
    #: Имя модератора, принявшего решение (или null).
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime
    look: PostLookAdmin | None
    deal: PostDealAdmin | None
    flags: PostFlags
    #: §12.2: внеочередной образ — одобренный уходит сразу, не сгорает в конце дня.
    out_of_turn: bool = False
    #: §12.1: у всех вещей образа готов пэкшот — образ дня можно одобрять. У сделки всегда true
    #: (пэкшотов у неё нет).
    packshot_ready: bool = False


class PostListOut(BaseModel):
    items: list[PostOut]
    total: int


class PostEditIn(BaseModel):
    text: str = Field(max_length=4096)
    version: int


class PostVersionIn(BaseModel):
    version: int


class PostRegenerateIn(BaseModel):
    """Без обоих id — «Другой текст»: случайный активный шаблон текста, не текущий; креатив
    прежний. С `creative_template_id` — этот креатив (текст прежний, если не задан и он)."""

    text_template_id: int | None = None
    creative_template_id: int | None = None
    version: int


class PostRejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=280)
    version: int


class PostMarkPublishedIn(BaseModel):
    tg_message_url: str | None = Field(default=None, max_length=300)


class TestSendOut(BaseModel):
    ok: bool
    error: str | None = None


class GenerateIn(BaseModel):
    kind: Literal["daily_look"]
    #: §12.2: «Собрать образ вне очереди» (модератор). Без флага — «Собрать заново» дня
    #: (супер-админ).
    out_of_turn: bool = False


class PostPackshotIn(BaseModel):
    """«Пэкшотить» (без `product_id` — все вещи без готового пэкшота) или «Пэкшотить заново»
    одну вещь (`product_id`; повтор платный)."""

    version: int
    product_id: int | None = None


# ── Приложение: образ из канала (§6.3) ─────────────────────────────────────────────────────────


class PostLookTemps(BaseModel):
    msk: int | None
    kzn: int | None
    spb: int | None


class PostLookMemberOut(BaseModel):
    #: Снятый с продажи товар → null: член показывается без перехода.
    product: ShopProductCard | None
    slot: str
    #: §12.1: пэкшот вещи из поста (вещь на белом) — для коллажа; строки товаров берут фото
    #: магазина из `product`. Null — пэкшота нет.
    packshot_url: str | None = None


class PostLookOut(BaseModel):
    public_id: str
    title: str
    for_date: date
    temps: PostLookTemps
    members: list[PostLookMemberOut]
