"""Wardrobe contract (D-66). `photo` is the effective display URL (cutout when ready, else the
original); `bg_status` drives the «убираем фон…» skeleton on the client."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    BgStatus,
    LookSlot,
    WardrobeDisplayMode,
    WardrobeSourceType,
    WardrobeWarmth,
)
from app.schemas.shop import ShopProductCard


class WardrobeShopProductRead(BaseModel):
    """Живая карточка товара, из которого снята вещь шкафа (владелец 22.09).

    Отдаётся рядом со снимком, а не вместо него: название и фото в шкафу застыли на момент
    добавления, а цена и наличие обязаны быть сегодняшними — иначе кнопка «в магазин» уводила бы
    за товаром по вчерашней цене. Отсутствует целиком (`shop_product = null`), когда карточки в
    каталоге больше нет: снятие фида её унесло, FK погас в NULL, вещь в шкафу осталась.
    """

    id: int
    title: str
    price: int
    store_name: str
    #: Товар ещё можно купить: ACTIVE и магазин включён. False — метку «хочу» показываем, кнопку
    #: «в магазин» гасим: вести человека за распроданным незачем.
    available: bool


class WardrobePairRead(BaseModel):
    """«Подобрать к ней в магазинах» (11д, волна 2): группы для ленты 13к и подписи."""

    groups: list[str]
    #: «Низ и обувь к этому свитеру» — подпись на карточке вещи.
    line: str
    #: «Низ и обувь к свитеру» — шапка ленты.
    title: str
    #: «К твоему свитеру» — строка на карточках выдачи.
    reason: str


class WardrobeItemRead(BaseModel):
    id: int
    source_type: WardrobeSourceType
    #: Провенанс товара магазина (SHOP_PRODUCT). None у OWN и у вещи, чей товар уехал из каталога
    #: (FK на SET NULL) — сама вещь при этом живёт дальше.
    shop_product_id: int | None = None
    #: Живая карточка этого товара. Заполняется на списке шкафа и правках вещи. В составе ОБРАЗА
    #: (`LookItemRead.item`) остаётся None — карточке образа цена магазина не нужна, а лишний запрос
    #: там на горячем ежедневном пути.
    shop_product: WardrobeShopProductRead | None = None
    title: str | None = None
    group_key: str | None = None
    # D-94: юзерская «полка». Имя клиент резолвит сам по GET /wardrobe/categories — ряды не тащат
    # join.
    custom_category_id: int | None = None
    # D-118: утепление вещи (LIGHT/MID/WARM). null — не распознано: такая вещь считается
    # погодной шкалой по кривой своей ГРУППЫ, ровно как считалась до D-118.
    warmth: WardrobeWarmth | None = None
    bg_status: BgStatus
    display_mode: WardrobeDisplayMode
    has_cutout: bool  # a real cutout exists (≠ original) → the «Без фона / Оригинал» toggle is live
    photo: str  # effective display URL per display_mode + bg_status
    #: Шкаф 2.0 (волна 2, 11д): «Подобрать к ней в магазинах» — только у своих вещей с понятным
    #: словом категории; иначе None, строки нет.
    pair: WardrobePairRead | None = None
    #: Слово категории («свитер») для строки «Категория · Свитер · верх» (11д); нет — None.
    category_word: str | None = None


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

    D-142: `max_items` удалён вместе с самим потолком размера шкафа. Оставлять число, которое
    ничего не ограничивает, значило бы врать клиенту — а суточные квоты сюда не годятся: они про
    темп, живут в Valkey и обнуляются каждый день.
    """

    max_custom_categories: int


class WardrobeItemsPage(BaseModel):
    """Энвелоп списка вещей (§4.7, блокирующая правка №10).

    Введён ДО подъёма лимита 50 сознательно: ретрофит формы ответа пришлось бы делать уже на
    наполненных шкафах, то есть ровно у тех, кому подъём лимита и нужен. Расчёт оправдался —
    D-142 включил пагинацию, не тронув ни одного поля.

    `next_cursor` теперь настоящий и непустой ровно тогда, когда клиент прислал `limit`. Без
    `limit` ответ прежний: весь шкаф одним куском и `next_cursor = null`.
    """

    items: list[WardrobeItemRead]
    # Считаются по ВСЕМУ шкафу одним SQL-агрегатом, а не по отданной странице (D-142). До
    # пагинации они брались из уже загруженных строк, и это было верно ровно пока список отдавался
    # целиком — теперь счётчики чипов иначе молча показывали бы размер страницы.
    total: int
    own_total: int  # единственный способ узнать число своих вещей, когда список идёт страницами
    #: Свои вещи БЕЗ уже отданных (D-142). Пороги экрана — seed, вход в разбор, строка нехватки —
    #: считаются по НЕМУ: отданная вещь остаётся в шкафу историей, но разбирать её больше нечего.
    #: Необязательное в зеркале клиента: OTA доезжает раньше деплоя бэка.
    own_live_total: int
    #: Товары магазина в шкафу (22.09). `total` с ними складывается из трёх разных вещей — свои,
    #: чужие из ленты, товары, — и «наполненность шкафа» по нему стала бы расти от карточек,
    #: которые человек даже не купил. Необязательное в зеркале клиента: OTA доезжает раньше
    #: деплоя бэка (тот же довод, что у `own_live_total`).
    shop_total: int = 0
    counts: WardrobeCounts
    limits: WardrobeLimits
    # id последней вещи страницы (keyset). Строка, а не число — форма поля пришла из D-106 и
    # менять её на живом контракте дороже, чем привести число к строке на одном конце.
    next_cursor: str | None = None


class SetGroupIn(BaseModel):
    group_key: str = Field(min_length=1, max_length=32)


class SetDisplayModeIn(BaseModel):
    display_mode: WardrobeDisplayMode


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


class LookLayout(BaseModel):
    """D-119: ручная раскладка вещи на сцене — ДЕЛЬТА к автоматической позе, не абсолют.

    `dx`/`dy` — доли размера кадра сцены, а не пиксели: одна и та же вещь рисуется плиткой лукбука,
    полной сценой композера и карточкой ленты, и в пикселях сдвиг разъехался бы между ними.
    Отсутствие объекта целиком (`layout is None`) означает «вещь руками не двигали» — рисуется
    ровно как до D-119."""

    dx: float = Field(ge=-1, le=1)
    dy: float = Field(ge=-1, le=1)
    scale: float = Field(ge=0.5, le=2)
    deg: float = Field(ge=-180, le=180)
    #: Вынос на передний план тапом. Счётчик, а не флаг: у нескольких вынесенных вещей выше та, у
    #: которой число больше. `None` — вещь не выносили, слой берётся из семантики (D-98).
    #: Потолок — чтобы счётчик не рос без границы: клиент нормализует набор при каждой записи.
    z: int | None = Field(default=None, ge=0, le=64)


class LookItemRead(BaseModel):
    slot: LookSlot
    item: WardrobeItemRead
    layout: LookLayout | None = None


class LookLayoutItemIn(BaseModel):
    wardrobe_item_id: int
    layout: LookLayout


class SetLookLayoutIn(BaseModel):
    """Раскладка приходит ЦЕЛИКОМ, одним запросом на «Готово», а не по вещи на каждый жест.

    Два следствия, оба нужные: пока палец возит вещь по сцене, сеть молчит (иначе это десятки
    запросов в секунду), и набор применяется атомарно — не бывает состояния «половина вещей
    переехала». Вещь, которой нет в списке, теряет раскладку: пустой список и есть «Сложить как
    было»."""

    items: list[LookLayoutItemIn] = Field(default_factory=list, max_length=32)


class SetLookMannequinIn(BaseModel):
    on: bool


class LookMissingRead(BaseModel):
    """Карточка образа (11г): пунктир «Не хватает: обувь · в магазинах ›» → лента с опорой (13к).
    Правило §27: слота нет — его закрывает вещь из магазина. Только в `GET /wardrobe/looks/{id}`."""

    group_key: str
    title: str
    where: str = "в магазинах"
    #: Шапка ленты: «Обувь к образу».
    query: str
    #: Опора ленты — вещь образа (её, если есть).
    anchor_id: int
    anchor_photo: str | None = None


class LookRead(BaseModel):
    id: int
    title: str | None = None
    items: list[LookItemRead]
    #: D-119: показывать ли силуэт формы под вещами ЭТОГО образа.
    mannequin: bool = True
    #: Это образ дня, а не собранный человеком. Клиенту нужно, чтобы выбрать между «Сохранить
    #: образ» и «Сохранить в мои образы»: у образа дня первая кнопка мертва по построению (состав
    #: совпадает с серверным), да и вела бы она не туда — правка писалась бы в строку образа дня.
    daily: bool = False
    #: B-77 этап 2 / §5 п.1: образ собран МИМО погоды (аварийный ослабленный проход). В БАЗОВОМ
    #: контракте, а не только у образа дня: флаг переживает сохранение копии (`copy_look`), и оба
    #: чтения — слейт и лукбук — обязаны видеть его одним полем. Клиент подписывает такой образ
    #: сам и НЕЗАВИСИМО от баджа (BA FR-3.2): бадж считается по текущей погоде и может молчать.
    off_weather: bool = False
    # §4.1: последний результат примерки цепочкой (presigned на чтении; None — не примеряли).
    # failed_slot != None — кадр частичный: этот слот надеть не вышло.
    tryon_result_url: str | None = None
    tryon_failed_slot: LookSlot | None = None
    # SWAP 2.0, волна 2 (`11-wave2-spec.md` 1.3) — все необязательные, старые клиенты их не читают.
    #: `daily` / `week` / `onboarding` / `manual` / …
    kind: str = "manual"
    reaction: str | None = None
    #: Откуда образ на полке: `liked` — копия «Нравится» (есть `src_look_id`), подпись «Понравился
    #: 21 октября»; `built` — собран ею, «Собран 9 октября». У системных образов — None.
    origin: Literal["liked", "built", "tryon"] | None = None
    #: Вид исходного образа у копии «Нравится» (`daily` / `week` / `onboarding`); исходного уже
    #: нет — None.
    liked_kind: str | None = None
    #: Время «Нравится» (= создания копии); у собранного — None, дата из `created_at`.
    liked_at: datetime | None = None
    created_at: datetime | None = None
    #: Знак сумки на полке: в образе есть вещь магазина. Считается из состава, поэтому верен и у
    #: образов, сохранённых до правила §27.
    has_shop: bool = False
    #: `tryon` — кадр на ней, `flat` — раскладка вещей пэкшотами.
    frame: Literal["tryon", "flat"] = "flat"
    #: Чего не хватает образу (сверка 26.10, C15). Считается только в карточке одного образа.
    missing: LookMissingRead | None = None


class WardrobeLadderRead(BaseModel):
    """1–2 свои вещи (11б): миниатюры своих и сколько не хватает до образа из своего."""

    items: list[WardrobeItemRead]
    need: int
    title: str
    missing_line: str | None = None


class WardrobeFirstSlotRead(BaseModel):
    """Пустой Шкаф (7б): место вещи образа входа — «Сними свой свитер»."""

    group_key: str
    label: str
    #: Вещь образа входа — её кадр бледно под подписью (холст `WardrobeFirst`).
    item: WardrobeItemRead | None = None


class WardrobeMissingRead(BaseModel):
    """Полный Шкаф (11): «К пальто не хватает сумки» — её вещь опорой и пэкшот магазина.
    `query` — шапка ленты 13к («Сумка к пальто»)."""

    anchor: WardrobeItemRead
    product: ShopProductCard
    group_key: str
    title: str
    where: str = "Подобрали в магазинах"
    query: str
    #: Строка на карточках ленты 13к: «К твоему пальто» · «её не хватало».
    reason_title: str
    reason_sub: str


class WardrobeHomeRead(BaseModel):
    """`GET /wardrobe/home` (волна 2, шаг 2): состояние экрана Шкафа 2.0. Ступень — по своим
    вещам (`OWN`, без отданных); нечего показать — блок `null`."""

    stage: Literal["empty", "few", "full"]
    looks_total: int
    own_count: int
    shop_count: int
    ladder: WardrobeLadderRead | None = None
    missing: WardrobeMissingRead | None = None
    first_slots: list[WardrobeFirstSlotRead] | None = None


class WeatherBadgeRead(BaseModel):
    """Как образ соотносится с погодой ПРЯМО СЕЙЧАС (owner 2026-08-26).

    Подбор делается один раз, на первом входе за сутки. На каждом следующем открытии
    пересчитывается только этот бадж — он и есть ответ на «а сейчас-то что». Тон отдаём отдельно от
    текста: красить подпись разбором строки на клиенте — это способ однажды перекрасить не то.
    """

    tone: str  # ok | cold | hot | wet
    text: str


class ComfortBandRead(BaseModel):
    """Полоса температур, в которой образ уместен. `None` на конце — граница открытая («от +4»,
    «до +20»). Самого поля нет вовсе, когда полоса не ограничена: у верха с низом она покрывает
    весь домен, и подпись выродилась бы в «для любой погоды»."""

    min_c: float | None = None
    max_c: float | None = None


class ModelPresetRead(BaseModel):
    """Готовая фигура в выборе. `url` публичный и постоянный — подписывать нечего, ПД тут нет."""

    id: str
    label: str
    url: str


class PhotoGuideRead(BaseModel):
    """Пара «так / не так» для инструкции «Как сфотографироваться» (§3.3).

    Ссылки, а не вшитые в бандл кадры (owner 2026-08-25): картинки инструкции — продуктовый сток
    того же рода, что готовые фигуры, и меняться должны без пересборки приложения.
    """

    good_url: str
    bad_url: str


class TryOnModelRead(BaseModel):
    """§3.3: на ком рендерятся карточки образа дня.

    `chosen_url` пуст — человек ещё не выбирал, и до выбора карточки на теле не рендерятся: это и
    экономит деньги (платим только за тех, кто дошёл до шага), и честнее — показывать чужую
    фигуру, которую не выбирали, незачем.
    """

    presets: list[ModelPresetRead]
    #: Что выбрано сейчас: id готовой фигуры либо `null`, если человек загрузил своё фото.
    chosen_preset_id: str | None = None
    #: Картинка выбранной модели (публичная ссылка для готовой, подписанная для своего фото).
    chosen_url: str | None = None
    #: Иллюстрации инструкции. Приезжают всегда — они не зависят от того, что человек выбрал.
    photo_guide: PhotoGuideRead


class SetModelPresetIn(BaseModel):
    preset_id: str = Field(min_length=1, max_length=16)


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


class LookReactionIn(BaseModel):
    """SWAP 2.0, волна 1 (§4): «Нравится / Не очень» с причинами; `null` — «Отменить»."""

    model_config = ConfigDict(extra="forbid")

    reaction: Literal["like", "meh"] | None
    reasons: list[str] = Field(default_factory=list, max_length=4)


class LookReactionOut(BaseModel):
    look_id: int
    reaction: Literal["like", "meh"] | None
    reasons: list[str]
    #: Копия «В Шкафу» после «Нравится» на образе дня; `None` — копии нет (образ входа, отмена).
    saved_look_id: int | None = None
