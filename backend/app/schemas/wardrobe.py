"""Wardrobe contract (D-66). `photo` is the effective display URL (cutout when ready, else the
original); `bg_status` drives the «убираем фон…» skeleton on the client."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.enums import BgStatus, LookSlot, WardrobeDisplayMode, WardrobeSourceType


class WardrobeItemRead(BaseModel):
    id: int
    source_type: WardrobeSourceType
    item_id: int | None = None  # provenance (FEED_ITEM); None for OWN
    title: str | None = None
    group_key: str | None = None
    # D-94: юзерская «полка». Имя клиент резолвит сам по GET /wardrobe/categories — ряды не тащат
    # join.
    custom_category_id: int | None = None
    bg_status: BgStatus
    display_mode: WardrobeDisplayMode
    has_cutout: bool  # a real cutout exists (≠ original) → the «Без фона / Оригинал» toggle is live
    photo: str  # effective display URL per display_mode + bg_status
    # FEED_ITEM the owner GAVE away (was giver + source Item HANDED_OVER) → grey + «Отдана»
    # (wardrobe.md §7.4). OWN / receiver-side / non-terminal → False.
    given_away: bool = False


class WardrobeCounts(BaseModel):
    """Серверные агрегаты списка (§4.7).

    `by_group` намеренно отдаёт СЫРОЙ `group_key`, а не пятёрку бакетов: коллапс 10 групп в
    бакеты живёт на клиенте (`lib/wardrobe.ts`), и вторая его копия здесь разъехалась бы с первой
    при следующей правке разбивки.

    Ключ `""` — вещь без группы. Сводить эти счётчики в бакеты можно ТОЛЬКО через `bucketOf`:
    это он делает `?? 'OTHER'`, а сам `collapseToBucket` на неизвестной строке возвращает `null`,
    и безгруппные вещи тихо выпали бы из бирок. Тот же капкан ловит легаси-`group_key` вне
    whitelist — поле раньше принимало любую строку до 32 символов.

    Вещь считается РОВНО ОДИН раз: в своей полке, если она есть, иначе в группе. Поэтому
    Σ by_group + Σ by_category == total, а Σ by_group сам по себе — нет (D-94 сломал старый
    инвариант намеренно).
    """

    by_group: dict[str, int]
    by_category: dict[int, int]


class WardrobeLimits(BaseModel):
    """Лимиты — с сервера, чтобы клиент не держал вторую копию числа.

    Пока никем не читаются: остаток в интерфейсе не показывается, в кап человек въезжает лбом
    через 422. Это осознанный долг, а не забытый провод — поверхность остатка проектируется вместе
    с подъёмом лимита, до тех пор врать числом на экране нечем.
    """

    max_items: int
    max_custom_categories: int


class WardrobeItemsPage(BaseModel):
    """Энвелоп списка вещей (§4.7, блокирующая правка №10).

    Введён ДО подъёма лимита 50 сознательно: ретрофит формы ответа пришлось бы делать уже на
    наполненных шкафах, то есть ровно у тех, кому подъём лимита и нужен. `next_cursor` пока
    всегда None — место под пагинацию занято, чтобы её включение осталось аддитивным.
    """

    items: list[WardrobeItemRead]
    total: int
    own_total: int  # против чего считается кап на свои фото (D-66, 50); импорт капается отдельно
    counts: WardrobeCounts
    limits: WardrobeLimits
    next_cursor: str | None = None


class AddFeedItemIn(BaseModel):
    item_id: int


class SetGroupIn(BaseModel):
    group_key: str = Field(min_length=1, max_length=32)


class SetDisplayModeIn(BaseModel):
    display_mode: WardrobeDisplayMode


class SetTitleIn(BaseModel):
    # Ручная правка названия: авто-детект (D-67) не всегда попадает. None/пустая строка = стереть.
    title: str | None = Field(default=None, max_length=120)


class WardrobeCustomCategoryRead(BaseModel):
    id: int
    name: str


class CreateCustomCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=24)


class SetCustomCategoryIn(BaseModel):
    custom_category_id: int


class DrawerOrderIn(BaseModel):
    # D-95: порядок ящиков комода; сервис фильтрует по whitelist и капу.
    order: list[str] = Field(max_length=64)


class DrawerOrderRead(BaseModel):
    order: list[str]


class DrawerColorsIn(BaseModel):
    # D-99: расцветки ящиков комода {ключ ящика: ключ расцветки}; сервис фильтрует формат и кап.
    colors: dict[str, str] = Field(max_length=64)


class DrawerColorsRead(BaseModel):
    colors: dict[str, str]


class ItemsOrderIn(BaseModel):
    # D-95: порядок вещей открытого шкафа (id в новом порядке).
    ids: list[int] = Field(max_length=300)


class LookItemRead(BaseModel):
    slot: LookSlot
    item: WardrobeItemRead


class LookRead(BaseModel):
    id: int
    title: str | None = None
    items: list[LookItemRead]
    # §4.1: последний результат примерки цепочкой (presigned на чтении; None — не примеряли).
    # failed_slot != None — кадр частичный: этот слот надеть не вышло.
    tryon_result_url: str | None = None
    tryon_failed_slot: LookSlot | None = None


class CreateLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class RenameLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class SetLookItemIn(BaseModel):
    wardrobe_item_id: int
    slot: LookSlot


class LookTryOnAccepted(BaseModel):
    """202 на постановку цепочки примерки образа (§4.1): результат приедет по WS
    (`look:tryon_step` → `look:tryon_done`/`look:tryon_partial`/`look:tryon_failed`)."""

    steps: list[LookSlot]  # порядок проходов (от тела наружу)
    total: int
    promo: bool  # промо-запуск — бесплатный, счётчик не тратится
    free_looks_left: int  # ДО этого запуска (списание — только по успеху, в воркере)
