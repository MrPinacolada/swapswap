"""Wardrobe contract (D-66). `photo` is the effective display URL (cutout when ready, else the
original); `bg_status` drives the «убираем фон…» skeleton on the client."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from app.models.enums import (
    BgStatus,
    LookSlot,
    WardrobeDisplayMode,
    WardrobeSourceType,
    WardrobeWarmth,
)


class WardrobeItemRead(BaseModel):
    id: int
    source_type: WardrobeSourceType
    item_id: int | None = None  # provenance (FEED_ITEM); None for OWN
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


class LookRead(BaseModel):
    id: int
    title: str | None = None
    items: list[LookItemRead]
    #: D-120: этот образ дня уже сохранён к себе. Кнопка тогда говорит «Сохранён», а не предлагает
    #: сохранить ещё раз — молчание и было причиной, по которой люди жали второй раз.
    saved: bool = False
    #: D-119: показывать ли силуэт формы под вещами ЭТОГО образа.
    mannequin: bool = True
    #: Это образ дня, а не собранный человеком. Клиенту нужно, чтобы выбрать между «Сохранить
    #: образ» и «Сохранить в мои образы»: у образа дня первая кнопка мертва по построению (состав
    #: совпадает с серверным), да и вела бы она не туда — правка писалась бы в строку образа дня.
    daily: bool = False
    # §4.1: последний результат примерки цепочкой (presigned на чтении; None — не примеряли).
    # failed_slot != None — кадр частичный: этот слот надеть не вышло.
    tryon_result_url: str | None = None
    tryon_failed_slot: LookSlot | None = None


class DailyWeatherRead(BaseModel):
    """Погода в карточке — ФАКТ, а не оценка. Балла уместности (0..100) здесь нет и быть не должно:
    это внутренний сигнал ранжирования, а показанный наружу он превращается в псевдообъективную
    оценку вкуса, которой у нас нет данных (гейт UX). Сигнал есть только на уровне группы вещей."""

    temp_c: float
    feels_like_c: float
    condition: str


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


class DailyLookRead(LookRead):
    """Образ дня = обычный образ плюс погодный бадж.

    `weather_badge` есть ВСЕГДА, когда известна погода, и в этом всё изменение от 2026-08-26.
    Прежняя редакция (`weather_note`) показывала подпись только у запасных вариантов, а молчание
    означало «всё в порядке» — и рассуждение было верным ровно до тех пор, пока образ считался
    свежим. Владелец переопределил задачу: подбор делается один раз, на первом входе за сутки, а на
    каждом следующем открытии пересчитывается только бадж. Тогда молчание перестаёт быть
    информацией: человек, вернувшийся вечером, не может отличить «всё ещё норм» от «мы просто
    ничего не считали».

    Это вердикт про СЕЙЧАС, а не диапазон уместности. Диапазон пробовали и сняли: он пересечение
    кривых групп, и осмысленным не бывает — при мягком пороге растягивается от осени до лета, при
    жёстком схлопывается в два градуса.

    `weather_note` оставлен для сборок, разошедшихся до этой правки: они читают только его.
    Убрать, когда таких сборок не останется."""

    weather_badge: WeatherBadgeRead | None = None
    weather_note: str | None = None


class DailySlateRead(BaseModel):
    """§3.3: образы, предложенные на сегодня.

    `looks` пуст — это НЕ ошибка. Либо шкаф не набирает скелет (тогда `missing_groups` называет
    недостающие группы, и клиент показывает приглашение «добавь низ», а не стену «шкаф слишком
    пуст»), либо всё, что есть, отсеяла погода.
    """

    date: date
    looks: list[DailyLookRead]
    #: Каких групп не хватает для подбора. Считается БЕЗ погоды: текст приглашения не должен
    #: меняться от того, что сегодня дождь.
    missing_groups: list[str]
    #: D-120: показать полноэкранный экран «образ на сегодня готов». Решает СЕРВЕР, а не клиент:
    #: условий четыре (есть образ, кадр дошёл, сегодня ещё не показывали, согласие есть), три из
    #: них живут здесь, и вторая их копия на клиенте разъехалась бы с первой.
    reveal: bool = False
    #: D-121: сегодняшнее предложение существует, но человек убрал его из ленты. Отличается от
    #: пустого `looks` по причине: там показывать нечего, здесь — не показываем по просьбе. Клиенту
    #: нужно, чтобы не сказать «в шкафу нет ничего подходящего» тому, у кого шкаф полный.
    hidden: bool = False
    weather: DailyWeatherRead | None = None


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
