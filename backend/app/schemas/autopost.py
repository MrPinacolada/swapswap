"""Контракт автопостинга (спека tg-autopost §11): источник правды для CRM, приложения, лендинга."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import DealSettledBy
from app.schemas.shop import ShopProductCard

KindLit = Literal["daily_look", "deal_done", "zodiac_look"]
#: D-184: повод шаблона текста рубрики (`season` или null).
TemplateOccasionLit = Literal["season"]
PackshotStatusLit = Literal["none", "pending", "done", "failed"]
GptImageStatusLit = Literal["pending", "done", "failed"]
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
    #: D-184: `season` — шаблон для поста в день смены знака (только у `zodiac_look`).
    occasion: TemplateOccasionLit | None = None


class TextTemplateCreateIn(BaseModel):
    kind: KindLit
    name: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    is_active: bool = True
    #: D-184: у вида не `zodiac_look` любое значение, кроме null, — 422.
    occasion: TemplateOccasionLit | None = None


class TextTemplatePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, min_length=1, max_length=4000)
    is_active: bool | None = None
    archived: bool | None = None
    #: D-184: поле в запросе меняет повод (явный null снимает); без поля повод не трогается.
    occasion: TemplateOccasionLit | None = None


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


class PostAutoPlacement(BaseModel):
    """§14.5: автораскладка вещи на холсте — левый верх и размер неповёрнутого бокса в пикселях
    холста, наклон слота (по часовой, как CSS) и семантический слой. Редактор CRM кладёт поверх
    дельты теми же формулами, что сервер (`scene.apply_deltas`)."""

    product_id: int
    x: float
    y: float
    w: float
    h: float
    deg: float
    z: int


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
    #: §14.5: слот вещи в образе и размер пэкшота (null, пока пэкшота нет); `auto` — поза на
    #: холсте, есть только у шаблона с холстом и когда пэкшоты всех вещей готовы.
    slot: str = ""
    packshot_w: int | None = None
    packshot_h: int | None = None
    auto: PostAutoPlacement | None = None
    #: D-184: скор вещи под знак рубрики (0..1); null у образа дня.
    sign_score: float | None = None


class PostLookStylistAdmin(BaseModel):
    """§13.8: кто собрал образ. `ok` — Opus (бейдж «Стилист: Opus»), иначе — подборщик по
    правилам; `why` — фраза модели для модератора, почему вещи вместе."""

    ok: bool
    why: str | None = None


class PostLookAdmin(BaseModel):
    members: list[PostLookMemberAdmin]
    #: None у постов, собранных до §13 (в `data` нет `stylist`).
    stylist: PostLookStylistAdmin | None = None
    #: D-184: вещь, по которой узнаётся знак (бейдж «по ней узнаётся знак»); null у образа дня.
    hero_product_id: int | None = None


class PostSignOut(BaseModel):
    """D-184: знак поста рубрики для бейджа CRM и приложения."""

    key: str
    name: str
    glyph: str


class PostDealAdmin(BaseModel):
    id: int
    city: str | None
    category: str | None
    settled_by: DealSettledBy | None
    settled_at: datetime | None


class PostFlags(BaseModel):
    account_deleted: bool = False


class PostLayoutItem(BaseModel):
    """§14.2: дельта вещи поверх автораскладки — как `LookLayout` гардероба: `dx`/`dy` в долях
    холста, `scale`, `deg` поверх наклона слота, `z` — счётчик выноса наверх (null — слой из
    семантики). Границы проверяет сервис (422 `autopost_layout_invalid` на весь набор)."""

    product_id: int
    dx: float = 0
    dy: float = 0
    scale: float = 1
    deg: float = 0
    z: int | None = None


class PostLayout(BaseModel):
    #: true — автораскладка (дельт нет или их сбросили); false — модератор двигал вещи.
    auto: bool
    items: list[PostLayoutItem]


class PostScene(BaseModel):
    """§14.5: холст шаблона для редактора. Сверх спеки — положение на подложке и её размер:
    полотно редактора ложится поверх приглушённого креатива ровно на место холста."""

    x: int
    y: int
    w: int
    h: int
    canvas_w: int
    canvas_h: int


class PostGptImage(BaseModel):
    """§16: картинка образа дня от GPT. `pending` — воркер рисует (CRM опрашивает карточку);
    `done` — применена как своя картинка (`image_custom`), бейдж «картинка GPT»; `failed` —
    причина в `error`, та же кнопка для повтора. Зависший `pending` старше 15 минут отдаётся
    как `failed`."""

    status: GptImageStatusLit
    error: str | None = None
    started_at: datetime | None = None
    #: Текущая своя картинка поста нарисована GPT: бейдж «картинка GPT». Повтор (`pending`,
    #: `failed`) поверх неё флаг не снимает; ручная загрузка снимает запись целиком.
    applied: bool = False


class PostOut(BaseModel):
    id: int
    kind: KindLit
    status: StatusLit
    #: D-184: знак и повод поста рубрики (`season` | `weekly` | `manual`); null у остальных.
    sign: PostSignOut | None = None
    occasion: str | None = None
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
    #: §14.2: раскладка холста (null — руками не двигали); холст шаблона (null у шаблона со
    #: слотами и у сделки); креатив нарисован из текущих пэкшотов и текущей раскладки — только
    #: тогда образ дня можно одобрять (включает `packshot_ready`).
    layout: PostLayout | None = None
    scene: PostScene | None = None
    layout_ready: bool = False
    #: §15: `image_url` — своя картинка модератора, а не собранный креатив. Пока она стоит,
    #: `packshot_ready` и `layout_ready` отдаются `true`: в канал уйдёт она, гейты §12/§14 не
    #: действуют.
    image_custom: bool = False
    #: §16: состояние картинки GPT (`null` — не запускали) и почему кнопка «Нарисовать GPT»
    #: закрыта (`null` — доступна): выключено, нет ключа, чужое качество, пост не образ дня.
    gpt_image: PostGptImage | None = None
    gpt_image_reason: str | None = None
    #: Подпись под вещами для картинки GPT (владелец 12.10): правка модератора или фраза
    #: стилиста; `null` — строки на картинке не будет. Только у образа дня.
    image_subtitle: str | None = None
    #: Подпись правили руками (иначе это фраза стилиста как есть).
    image_subtitle_edited: bool = False


class PostListOut(BaseModel):
    items: list[PostOut]
    total: int


class PostEditIn(BaseModel):
    text: str = Field(max_length=4096)
    version: int


class PostImageSubtitleIn(BaseModel):
    """Подпись под вещами для картинки GPT. Пустая строка — без подписи; `reset` — вернуть фразу
    стилиста (тогда `subtitle` не смотрится)."""

    subtitle: str = Field(default="", max_length=400)
    reset: bool = False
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
    kind: Literal["daily_look", "zodiac_look"]
    #: §12.2: «Собрать образ вне очереди» (модератор). Без флага — «Собрать заново» дня
    #: (супер-админ).
    out_of_turn: bool = False
    #: D-184: ключ знака для `kind='zodiac_look'` («Собрать образ» в карточке знака, модератор;
    #: повод `manual`). Неизвестный знак — 422.
    sign: str | None = Field(default=None, max_length=16)


# ── CRM: страница «Звёзды» (D-184, §18.8) ──────────────────────────────────────────────────────


class ZodiacGroupCoverage(BaseModel):
    strong: int = 0
    total: int = 0


class ZodiacCoverageOut(BaseModel):
    """Покрытие каталога под знак: сильные вещи по группам, доля размеченных, hero-кандидаты,
    магазины и вердикт с заметками («мало обуви», «не размечено 40%»)."""

    groups: dict[str, ZodiacGroupCoverage] = Field(default_factory=dict)
    tagged_share: float = 0.0
    hero_candidates: int = 0
    connectors: int = 0
    verdict: Literal["ok", "thin", "none"] = "none"
    notes: list[str] = Field(default_factory=list)


class ZodiacWordsOut(BaseModel):
    colors: str
    materials: str
    style: str
    avoid: str


class ZodiacPostRef(BaseModel):
    id: int
    status: StatusLit
    for_date: date | None
    published_at: datetime | None = None
    occasion: str | None = None
    fail_reason: str | None = None


class ZodiacSignOut(BaseModel):
    key: str
    name: str
    name_gen: str
    name_dat: str
    glyph: str
    starts: str  # MM-DD
    ends: str  # MM-DD
    dates_text: str
    archetype: str
    palette: list[str]
    words: ZodiacWordsOut
    hero_rule: str
    is_season: bool
    coverage: ZodiacCoverageOut
    live_post: ZodiacPostRef | None
    last_post: ZodiacPostRef | None
    posts_total: int


class ZodiacSeasonOut(BaseModel):
    key: str
    name: str
    glyph: str
    starts: date
    ends: date


class ZodiacNextOut(BaseModel):
    key: str
    name: str
    glyph: str
    starts: date


class ZodiacScheduleOut(BaseModel):
    enabled: bool
    autopost_enabled: bool
    weekdays: list[int]
    next_auto: date | None


class ZodiacPageOut(BaseModel):
    today: date
    season: ZodiacSeasonOut
    next: ZodiacNextOut
    schedule: ZodiacScheduleOut
    signs: list[ZodiacSignOut]


class PostPackshotIn(BaseModel):
    """«Пэкшотить» (без `product_id` — все вещи без готового пэкшота) или «Пэкшотить заново»
    одну вещь (`product_id`; повтор платный)."""

    version: int
    product_id: int | None = None


class PostLayoutIn(BaseModel):
    """§14.5: раскладка целиком, одним запросом на «Сохранить и перерисовать». Вещь, которой
    нет в списке, остаётся на автораскладке."""

    version: int
    items: list[PostLayoutItem] = Field(default_factory=list, max_length=32)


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


class PostLookSceneOut(BaseModel):
    """§14.4: размер холста сцены в пикселях — приложению для пропорции кадра (холст шаблона не
    обязан быть 2:3)."""

    w: int
    h: int


class PostLookOut(BaseModel):
    public_id: str
    title: str
    for_date: date
    temps: PostLookTemps
    members: list[PostLookMemberOut]
    #: §14.4: собранная сцена (те же пэкшоты на одном холсте, без шапки шаблона) — экран «Образ
    #: из канала» показывает её одним кадром вместо коллажа. Null — холста у поста нет.
    scene_url: str | None = None
    #: Размер этого холста; null вместе со `scene_url` (приложение тогда берёт 2:3).
    scene: PostLookSceneOut | None = None
    #: D-184 (приложению, этап 2): знак, повод и характер знака у образа рубрики; null у образа дня.
    sign: PostSignOut | None = None
    occasion: str | None = None
    archetype: str | None = None
