"""SWAP Shop contract (D-0.36, 08-ui-final §1.5) — источник правды для TS-зеркала мобилки.

Инварианты контракта (§0):
- **Только финальная цена** (D-0.25): `old_price` есть в БД, но ни в одной схеме здесь его нет.
  Скидка наружу выходит только косвенно — чипом «Дешевле на N ₽» в избранном (`price_drop`,
  разница между ценой на момент сохранения и текущей), без зачёркнутой цены.
- Баллов, холдов и сделок у товаров нет — в схемах нет ни `price_points`, ни `state`.
- `user_id` наружу не уходит нигде; `ShopOutResponse.url` несёт subid = хэш сессии.
- Деньги — целые рубли.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.models.enums import ItemSize, LookSlot, ShopProductStatus
from app.schemas.swipe import SignalFieldsIn, clamped_bool, clamped_int

#: Имена признаков профиля, которые запрос может зафиксировать (`ShopDecisionIn.fixed`).
FIXED_FEATURES: frozenset[str] = frozenset(
    {"atom", "color1", "print", "fit", "silhouette", "length", "price_band", "store"}
)


class ShopStoreBrief(BaseModel):
    """Магазин на карточке (D-0.20) и в списках: только имя — `display_name` коннектора
    («O'STIN»), строкой бренда над названием товара (D-0.45, амендмент 2, как у Lamoda).
    Логотипа на карточке нет: вордмарки сетей 6:1–9:1 не садятся ни в чип, ни сами по себе;
    широкий логотип живёт на экране магазина (`ShopStoreRead.logo_wide_url`)."""

    id: int
    name: str


class ShopPictureRead(BaseModel):
    """Одно фото товара: `url` показать, `band_url` под инфо-полосу (PNG с альфой), `blurhash`
    до загрузки. До обработки воркером есть только `url` (оригинал с CDN магазина)."""

    url: str
    band_url: str | None = None
    blurhash: str | None = None
    w: int | None = None
    h: int | None = None
    # Высота полосы в px превью (воркер `shop_media`): клиент выравнивает полосу с фото по нему.
    band_h: int | None = None
    # 23.09: кроп до вещи по рамке нейронки (D-0.46 `box` + отступ `SHOP_FRAMES_CROP_PAD`) — доли
    # кадра [left, top, right, bottom], 0..1. Один на товар: только у кадра с `wardrobe=True`
    # (он идёт и в пэкшот, и в примерку), у остальных None. Это то, что реально отрежется при
    # импорте в шкаф; лента сама по нему НЕ кропит (владелец: лента без кропа).
    crop: list[float] | None = None
    # Этот кадр уедет в шкаф (`shop_frames.wardrobe_frame`): лучший пэкшот, иначе лучший для
    # примерки, иначе первый кадр порядка показа.
    wardrobe: bool = False


class ShopProductCard(BaseModel):
    """Карточка для колоды ленты, сетки магазина и списка избранного (одна на все места)."""

    id: int
    title: str
    price: int  # рубли, финальная цена (D-0.25)
    # Фото по порядку из фида: до `shop_media` это оригинал с CDN магазина, после — наше превью
    # из S3; чёрточки галереи по `photo_count`. У Zarina одно фото → чёрточек нет (§2.2).
    pictures: list[str]
    # Те же фото с полосой и blurhash (стык воркер ↔ карточка-стекло, D-0.20): `band_url` и
    # `blurhash` None, пока воркер не обработал фото — тогда карточка рисует полосу сама.
    pictures_meta: list[ShopPictureRead] = []
    # Полоса ПЕРВОГО фото (обратная совместимость с ранними клиентами; = pictures_meta[0].band_url).
    band_blur_url: str | None = None
    store: ShopStoreBrief
    # False у магазинов без размеров в фиде → на экране «Размеры на сайте магазина».
    has_sizes: bool
    # Метки размеров в наличии («44», «S», «One Size») — чип на карточке; пусто при
    # `has_sizes = false` или если всё распродано.
    sizes_in_stock: list[str]
    photo_count: int
    # ACTIVE в ленте; SOLD_OUT — штамп «РАСПРОДАНО» в сохранённых (19-feed-mapping §5 п.3).
    status: ShopProductStatus
    # Тип-группа нашего атомика (D-44): карточка гейтит «Try on» по ней, как у вещи; None пока
    # узел фида не смаплен.
    group_key: str | None = None
    # Товар УЖЕ лежит в гардеробе этого человека (22.09). Имя и смысл — зеркало `in_wardrobe` у
    # вещи (B-80, `FavoriteItemRead`): состояние кнопки «В гардероб» приезжает с сервера, а не
    # живёт в локальном стейте карточки и умирает вместе с ней. Данным вреда от этого не было бы
    # (`add_shop_product` идемпотентен партиал-юником), но интерфейс предлагал бы уже сделанную
    # работу второй раз.
    #
    # Считается ОДНИМ запросом на страницу (`shop_product_id IN (…)`), а не подзапросом на
    # карточку. При выключенном `WARDROBE_ENABLED` всегда false: весь роутер `/wardrobe` в этом
    # режиме отвечает 404, кнопки на клиенте нет, и запрос ради заведомо пустого ответа не нужен.
    in_wardrobe: bool = False
    # Примерка товара из ленты доступна (05.10): группа примеряемая, ветка не детская и есть кадр,
    # годный провайдеру (`shop_service.tryon_available`, выбор кадра — `shop_frames.tryon_frame`).
    # Карточка рисует пилюлю «Try on» по этому флагу, а не по `group_key`: оценок кадров клиент не
    # знает, и пилюля без годного кадра обещала бы то, в чём `POST /tryon` откажет. Дефолт false:
    # сборка до флага пилюлю у товара всё равно не обслуживала.
    tryon_available: bool = False


class ShopSkuRead(BaseModel):
    id: int
    size_label: str
    # Наша шкала (D-52); None = метка не распознана, показывается `size_label` как есть.
    size: ItemSize | None = None
    # Остаток по фиду; None = сеть не отдаёт (считаем «в наличии»).
    stock: int | None = None
    # Рубли; None = цена карточки.
    price: int | None = None


class ShopProductAttrs(BaseModel):
    """«Состав и сезон» на экране товара (19-feed-mapping §4)."""

    materials: list[str] = []
    season: str | None = None
    color: str | None = None
    # Все цвета склеенной карточки (D-0.38): у Ostin вариант цвета это отдельный оффер, и одна
    # футболка в семи цветах — одна карточка. Один цвет или пусто — строки «Цвета» на экране нет.
    colors: list[str] = []


class ShopStoreDetailBrief(ShopStoreBrief):
    """Строка магазина на экране товара: имя → экран магазина, юрлицо и ИНН для пометки рекламы."""

    legal_name: str | None = None
    inn: str | None = None
    site_url: str | None = None
    # Строка условий текстом («Продавец и условия покупки на сайте магазина» — 08-ui-final §2.5).
    conditions_text: str | None = None


class ShopMySizeRead(BaseModel):
    #: Как размер написан у неё в мерках: буква у одежды («M»), число у обуви («38»).
    label: str


class ShopProductDetail(ShopProductCard):
    """Экран товара (12): карточка + SKU + магазин + пометка рекламы (D-0.31)."""

    skus: list[ShopSkuRead]
    vendor: str | None = None
    attrs: ShopProductAttrs
    # Описание товара из фида; None у магазинов, которые его не отдают (тогда блока нет).
    description: str | None = None
    # Готовая строка «Реклама · <рекламодатель>» из магазина; erid — свой у товара или
    # магазинный по умолчанию. Мобилка рисует ОДНУ строку «Реклама · … · erid …».
    ad_mark_text: str | None = None
    erid: str | None = None
    store: ShopStoreDetailBrief
    # Хост сайта магазина («finn-flare.ru») — подпись под кнопкой «В магазин», чтобы человек
    # видел, куда уйдёт, ДО тапа. Сама партнёрская ссылка выдаётся только `POST …/out`.
    destination_host: str | None = None
    # SWAP 2.0, волна 2 (3.3): «✓ Твой размер M есть» — её размер для группы товара известен
    # (мерки) и такой SKU в наличии. Иначе None, строки нет (сумки, нет мерок, нет SKU).
    my_size: ShopMySizeRead | None = None
    # Волна 2: в её сохранённом ли товар. Экран открывается и не из ленты (строка «Сегодня»,
    # «Похожие», диплинк), а сердце на нём должно говорить правду, не параметр навигации.
    saved: bool = False


class ShopStoreRead(BaseModel):
    """Экран магазина (14): шапка в грамматике публичного профиля + сетка товаров."""

    id: int
    name: str
    legal_name: str | None = None
    inn: str | None = None
    site_url: str | None = None
    # Широкий логотип (240×80 pt, поля срезаны) — шапка экрана магазина; из логотипа сети
    # автоматически при снятии (D-0.45). None, пока не сделан или у сети его нет → буква имени.
    # Единственный логотип магазина в приложении.
    logo_wide_url: str | None = None
    conditions_text: str | None = None
    ad_mark_text: str | None = None
    # D-0.28: города с офлайн-магазинами сети (из CRM) — строка «Магазины в <городе>».
    cities: list[str]
    products_count: int  # ACTIVE
    items: list[ShopProductCard]
    next_cursor: str | None = None


class ShopFilterCategory(BaseModel):
    key: str
    name: str
    count: int
    # D-44: тип-группа атомика (BOTTOMS, FOOTWEAR…). По ней мобилка складывает строки шторки в
    # десяток раскрывающихся групп вместо облака из тридцати чипов. РУССКОЕ имя группы сюда НЕ
    # едет: оно уже отдаётся в `GET /categories`, и вторая копия словаря разъехалась бы с первой
    # молча. None — у легаси-категории с пустым `group_key` (server_default ""): такая строка
    # ляжет в список без группы, а не пропадёт.
    group_key: str | None = None


class ShopFilterSize(BaseModel):
    key: ItemSize
    label: str
    count: int


class ShopFilterStore(BaseModel):
    id: int
    name: str
    count: int


class ShopFilterOnly(BaseModel):
    """Есть ли смысл показывать тумблер «Есть мой размер» на этой ленте: false — ни одного товара
    под тумблером нет, строка в шторке фильтров прячется. «Со скидкой» убран (владелец 25.09:
    скидки магазина не показываем и не учитываем)."""

    my_size: bool


class ShopFilterColor(BaseModel):
    """Семья цвета (`shop_color_map.FAMILIES`) и сколько товаров под неё в скоупе без оси цвета."""

    key: str
    count: int


class ShopFilterDetail(BaseModel):
    """Значение оси деталей (`axis`: print / fit / silhouette / length; `key`: код оси, у принта
    ещё `PRINT` = «с принтом, любым») и сколько товаров в скоупе без этой оси."""

    axis: str
    key: str
    count: int


class ShopFilterWithout(BaseModel):
    """«Сколько станет, если снять этот чип»: `chip` — categories / sizes / price / stores /
    colors / print / fit / silhouette / length / q (кадр «нашлось мало», 04-architecture.md §5)."""

    chip: str
    count: int


class ShopFilters(BaseModel):
    """`GET /shop/filters?position` — источники чипов шторки фильтров (15). Считается по ACTIVE
    товарам позиции; категории — только атомики, у которых есть товары.

    С параметрами скоупа (те же, что у ленты: поиск 02.10) добавляются `total`, `without`,
    `colors` и `details` по текущему выбору; без них они пусты."""

    categories: list[ShopFilterCategory]
    sizes: list[ShopFilterSize]
    # Пресеты «до N ₽» (08-ui-final §2.3); `None` в конце = «любая».
    price_presets: list[int]
    stores: list[ShopFilterStore]
    only: ShopFilterOnly
    # Сервер умеет поиск и новые оси: приложение показывает поле поиска, цвет и детали только
    # при `true`. Бэк с поиском шлёт `true` всегда; бэк до поиска поля не шлёт вовсе.
    search: bool = False
    total: int | None = None
    colors: list[ShopFilterColor] = Field(default_factory=list)
    details: list[ShopFilterDetail] = Field(default_factory=list)
    without: list[ShopFilterWithout] = Field(default_factory=list)


class ShopSearchParsed(BaseModel):
    """`GET /shop/search/parse?q=…` — как бэк понял запрос (`shop_search.parse_query`): клиент
    рисует чипы по осям, остаток слов (`rest`) уходит в ленту параметром `q`, `negated` — оси,
    снятые словом «без». `result_count` — сколько товаров под этим разбором."""

    category_keys: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)
    print: list[str] = Field(default_factory=list)
    fit: list[str] = Field(default_factory=list)
    silhouette: list[str] = Field(default_factory=list)
    length: list[str] = Field(default_factory=list)
    price_max: int | None = None
    sizes: list[ItemSize] = Field(default_factory=list)
    rest: list[str] = Field(default_factory=list)
    negated: dict[str, list[str]] = Field(default_factory=dict)
    result_count: int = 0


class ShopReasonThumbRead(BaseModel):
    """Мини-кадр вещи образа у строки «почему» (холст 13а); `own` — своя вещь, с каймой."""

    url: str
    own: bool


class ShopCardReasonRead(BaseModel):
    """Строка «почему» на карточке вертикальной ленты (волна 2, 6.2): только когда вещь закрывает
    пустое место её образа на полке. «Закроет твой образ «На выпускной»» / «к нему не хватало
    обуви». Клиент возвращает `reason_kind = look_gap` в решении."""

    look_id: int
    title: str
    sub: str
    thumbs: list[ShopReasonThumbRead] = Field(default_factory=list)


class ShopFeedCard(ShopProductCard):
    """Карточка колоды `GET /shop/feed`: та же форма + служебная пометка выдачи (S-LOG).

    `explore` — карточка пришла ε-подмесом, а не по рангу. Клиент возвращает её в теле решения
    (`ShopDecisionIn.explore`), и журнал отделяет разведку от ранжированного без пересчёта на
    сервере. Только в ленте: в сохранённых и сетке магазина подмеса нет."""

    explore: bool = False
    # SWAP 2.0 (волна 2, 6.2): строка «почему»; нет — строки нет. Колода 1.x поле не читает.
    reason: ShopCardReasonRead | None = None


class ShopFeedBoundary(BaseModel):
    """Граница стадии поиска (вариант Б, 04-architecture.md §5): точный скоуп кончился, и
    следующая страница по `next_cursor` идёт без чипов `dropped` (`print`, `fit`, `silhouette`,
    `length`, `colors`, `price`); `next_count` — сколько там товаров. Клиент вставляет карточку-
    разделитель между этой страницей и следующей."""

    dropped: list[str]
    next_count: int


class ShopFeedPage(BaseModel):
    items: list[ShopFeedCard]
    # Непрозрачная строка; null = колода кончилась (→ экран «Открыть SWAP Даром», 11).
    next_cursor: str | None = None
    # Поиск (02.10): сколько нашлось по точному скоупу (только первая страница с фильтром),
    # стадия ослабления этой страницы (0 — точный скоуп) и граница перед следующей стадией.
    total: int | None = None
    stage: int = 0
    boundary: ShopFeedBoundary | None = None
    # Волна 2, «Похожие» (13ж): заголовок шапки «Похожие на это платье» по атомику товара; None —
    # слова для атомика нет, клиент пишет просто «Похожие».
    title: str | None = None


#: Откуда человек ушёл в магазин (05.10): экран товара, открытый из ленты, сохранённых, сетки
#: магазина или гардероба, либо шторка примерки (`tryon`). Уезжает в событие `shop_out`.
SHOP_OUT_ENTRIES: frozenset[str] = frozenset(
    {
        "feed",
        "favorites",
        "store",
        "wardrobe",
        "tryon",
        # SWAP 2.0, волна 2 (5.1 п. 8): входы мостика в партнёрку по поверхностям — лента 2.0,
        # лента с опорой «Не хватает» (13к), Шкаф «Из магазинов», «где взять» в образе, строка
        # «не хватает» в Шкафу, слот «Сегодня». Не длиннее 16 (`shop_out_clicks.surface`).
        "feed2",
        "feed2_query",
        "wardrobe_shop",
        "look_card",
        "wardrobe_missing",
        "today_slot",
        # Волна 3: «Вещи в твоём направлении» на результате мудборда, лента «В твоём
        # направлении», «Не хватает …» в карте знака.
        "mood",
        "style_feed",
        # «В духе знака» — лента с карты знака.
        "sign_feed",
        "stars",
        # Шаг 6: экран товара из пуша «Подешевело то, что подойдёт».
        "push_taste",
        # Волна 4: экран товара из ответа Нити (строка «не хватает», плитка образа).
        "stylist",
    }
)


class ShopOutIn(BaseModel):
    sku_id: int | None = None
    # Строка, а не `Literal`: это метка для аналитики на денежной ручке, и незнакомое значение
    # от будущей сборки обязано молча стать «не знаем», а не отказом в уходе в магазин.
    entry: str | None = None
    # Волна 2: уход с ε-показа ленты — отношение «ранжирование против случайного» по уходам.
    explore: bool | None = None

    @field_validator("entry", mode="before")
    @classmethod
    def _known_entry(cls, v: object) -> str | None:
        return v if isinstance(v, str) and v in SHOP_OUT_ENTRIES else None

    @field_validator("explore", mode="before")
    @classmethod
    def _clamp_explore(cls, v: object) -> bool | None:
        return clamped_bool(v)


class ShopLookMemberRead(BaseModel):
    """Вещь в карточке образа (05.10): своя из шкафа, сохранённая или товар Shop по вкусу."""

    slot: LookSlot
    kind: Literal["own", "saved", "shop"]
    wardrobe_item_id: int | None = None
    product: ShopProductCard | None = None
    photo_url: str | None = None
    title: str


class ShopLookCardRead(BaseModel):
    """Карточка образа в колоде Shop (05.10, холст кадры 12–13)."""

    members: list[ShopLookMemberRead]
    title: str
    kicker: str
    temp: int | None = None
    signature: str


#: id в границах int4 (security 05.10, L-1): иначе огромное число доходит до asyncpg и даёт 500.
DbId = Annotated[int, Field(ge=1, le=2_147_483_647)]


class ShopLookApplyMember(BaseModel):
    slot: LookSlot
    wardrobe_item_id: DbId | None = None
    product_id: DbId | None = None


class ShopLookApplyIn(BaseModel):
    """«Примерить в гардеробе»: состав карточки как есть."""

    members: list[ShopLookApplyMember] = Field(min_length=1, max_length=6)
    title: str = Field(max_length=80)
    # `signature` клиента больше не читается (security 05.10, L-3): состав, по которому карточка
    # не повторяется, сервер считает сам из `members`. Старый клиент его присылает — игнорируем.


class ShopLookApplyOut(BaseModel):
    look_id: int
    added: int


class ShopMissedRead(BaseModel):
    """Товар на полке «Мимо» в избранном (05.10): свежий свайп влево в ленте Shop, который можно
    отменить тапом. Зеркало `MissedItemRead` у вещей Даром, только товар приезжает карточкой."""

    product: ShopProductCard
    # Когда смахнули (последний раз: повторный скип сдвигает время). Окно возврата считается от
    # него, как у вещей (`swipe_missed_window_hours`).
    swiped_left_at: datetime


class ShopOutResponse(BaseModel):
    # Партнёрская ссылка с подставленным subid (хэш сессии). Открывать в системном браузере
    # одним тапом, без шторки (D-0.22).
    url: str


#: Допустимые слова довеска вертикальной ленты (04 §5). `exit` — как вещь ушла с экрана:
#: медленный протяг, флик, пролёт по инерции; `reason_kind` — строка «почему» на карточке (6.2).
DECISION_WORDS: dict[str, frozenset[str]] = {
    # `stylist` и `today` (волна 4, 7.2 и 7.4) ставит сервер: реакции на образы Нити и «Сегодня»
    # и показы вещей в ответе Нити — сигналы вкуса без dwell, в нормы внимания не входят.
    "ui": frozenset({"deck", "vertical", "stylist", "today"}),
    "source": frozenset(
        {"feed", "search", "similar", "missing", "look", "saved", "style", "tryon"}
    ),
    "gesture": frozenset({"scroll", "dismiss", "button", "double_tap"}),
    "exit": frozenset({"drag", "flick", "inertia"}),
    "reason_kind": frozenset({"look_gap", "anchor"}),
}
#: Жесты, осмысленные для скипа: остальные у скипа становятся None («смахнула», как раньше).
SKIP_GESTURES: frozenset[str] = frozenset({"scroll", "dismiss"})
VIEW_MS_TOTAL_MAX = 600_000
RETURNS_MAX = 50
#: Скорость жеста, pt/с (спека 5.1 п. 1): быстрее 20 000 пальцем не бывает — это мусор.
EXIT_V_MAX = 20_000


class ShopDecisionIn(SignalFieldsIn):
    """Тело решения по карточке Shop: сердце, снятие сердца, скип, «в гардероб» (план ленты 25.09,
    S-LOG). Имена и типы — ровно те, что у тела свайпа Даром (`SignalFieldsIn`): `interaction_id`,
    `dwell_ms`, `photo_views`, `zoomed`, `position`, `session_seq`; плюс `explore` — карточка
    пришла ε-подмесом. Всё опционально и по доктрине «клэмп, не 422»: старый клиент шлёт пустое
    тело или не шлёт его вовсе, и действие проходит как раньше."""

    explore: bool | None = None
    # Поиск (02.10): какие признаки зафиксировал активный запрос в момент решения — `atom`,
    # `color1`, `print`, `fit`, `silhouette`, `length`, `price_band`, `store`. Профиль такому
    # решению эти признаки не кредитует (правило против петли, 04-architecture.md §6). Чужие
    # имена отбрасываются, не 422.
    fixed: list[str] | None = Field(default=None, max_length=8)

    @field_validator("explore", mode="before")
    @classmethod
    def _clamp_explore(cls, v: object) -> bool | None:
        return clamped_bool(v)

    @field_validator("fixed", mode="before")
    @classmethod
    def _clamp_fixed(cls, v: object) -> list[str] | None:
        if not isinstance(v, list):
            return None
        keep = [x for x in v if isinstance(x, str) and x in FIXED_FEATURES]
        return list(dict.fromkeys(keep))[:8] or None

    # Вертикальная лента 2.0 (`11-wave2-spec.md` 5.1 п. 1, `04-feed-vertical-signals.md` §5). У ВСЕХ
    # решений, не только у скипа: иначе сердце из ленты легло бы с `ui = NULL`, то есть «колода».
    # Чужое значение → None, как остальной довесок.
    ui: str | None = None
    source: str | None = None
    gesture: str | None = None
    view_ms_total: int | None = None
    returns: int | None = None
    exit: str | None = None
    exit_v: int | None = None
    reason_kind: str | None = None

    @field_validator("ui", "source", "gesture", "exit", "reason_kind", mode="before")
    @classmethod
    def _clamp_word(cls, v: object, info: ValidationInfo) -> str | None:
        return v if isinstance(v, str) and v in DECISION_WORDS[info.field_name or ""] else None

    @field_validator("view_ms_total", mode="before")
    @classmethod
    def _clamp_view_total(cls, v: object) -> int | None:
        return clamped_int(v, VIEW_MS_TOTAL_MAX)

    @field_validator("returns", mode="before")
    @classmethod
    def _clamp_returns(cls, v: object) -> int | None:
        return clamped_int(v, RETURNS_MAX)

    @field_validator("exit_v", mode="before")
    @classmethod
    def _clamp_exit_v(cls, v: object) -> int | None:
        return clamped_int(v, EXIT_V_MAX)


class ShopSkipIn(ShopDecisionIn):
    """Тело скипа: сигнальный довесок решения (S-LOG) + `filtered` (M14, план ленты 25.09).
    Необязательное: старые линии OTA шлют голый POST, и такой скип идёт во вкус с полным весом."""

    # Скип сделан под активным фильтром ленты (категория, размер, цена, магазин, скидка): во вкус
    # он идёт с весом `taste_filtered_skip_w`, а не как отказ от категории.
    filtered: bool | None = None

    @field_validator("filtered", mode="before")
    @classmethod
    def _clamp_filtered(cls, v: object) -> bool | None:
        return clamped_bool(v)


#: Пакет просмотров — раз в страницу ленты (10 вещей), с запасом на повторные проходы.
VIEWS_BATCH_MAX = 50
_VIEW_MS_MAX = 600_000
_SEQ_MAX = 32_767


class ShopViewIn(BaseModel):
    """Показ без строки решения (`11-wave2-spec.md` 5.1 п. 6): пролёт быстрее 0,5 с, повторный
    проход, показ с плюсом без сердца («Примерить», «Похожие», шторка «В магазин»). Сам уход в
    магазин к товару с человеком сюда не пишется (D-60). Довесок — по доктрине «клэмп, не 422»:
    кривая строка становится None, пакет не падает; `product_id` — обычная валидация."""

    product_id: int = Field(ge=1, le=2**63 - 1)
    session_seq: int | None = None
    visible_ms: int | None = None
    gesture: str | None = None
    returns: int | None = None
    ui: str | None = None
    explore: bool | None = None
    page: int | None = None
    source: str | None = None
    reason_kind: str | None = None
    exit_v: int | None = None

    @field_validator("ui", "source", "gesture", "reason_kind", mode="before")
    @classmethod
    def _clamp_word(cls, v: object, info: ValidationInfo) -> str | None:
        return v if isinstance(v, str) and v in DECISION_WORDS[info.field_name or ""] else None

    @field_validator("session_seq", "page", mode="before")
    @classmethod
    def _clamp_seq(cls, v: object) -> int | None:
        return clamped_int(v, _SEQ_MAX)

    @field_validator("visible_ms", mode="before")
    @classmethod
    def _clamp_visible(cls, v: object) -> int | None:
        return clamped_int(v, _VIEW_MS_MAX)

    @field_validator("returns", mode="before")
    @classmethod
    def _clamp_returns(cls, v: object) -> int | None:
        return clamped_int(v, RETURNS_MAX)

    @field_validator("exit_v", mode="before")
    @classmethod
    def _clamp_exit_v(cls, v: object) -> int | None:
        return clamped_int(v, EXIT_V_MAX)

    @field_validator("explore", mode="before")
    @classmethod
    def _clamp_explore(cls, v: object) -> bool | None:
        return clamped_bool(v)


class ShopViewsIn(BaseModel):
    views: list[ShopViewIn] = Field(max_length=VIEWS_BATCH_MAX)


class ShopFavoriteResponse(BaseModel):
    # Сколько сохранённых ещё не просмотрено во вкладке — счётчик на сердце в баре (D-0.21).
    unseen_count: int = Field(ge=0)


#: Откуда открыт экран товара, на котором нажали «В гардероб» (мобилка: параметр роута `from`).
#: Волна 4: `stylist` — ♥ на образе Нити кладёт его вещи магазина в Шкаф (решение 21.10).
ShopWardrobeEntry = Literal["feed", "favorites", "store", "wardrobe", "stylist"]


class ShopWardrobeIn(ShopDecisionIn):
    """Тело «в гардероб» (хвост D-0.47, 23.09: «откуда нажали — лента / избранное / экран
    товара»). Своё имя и свой закрытый набор, а не `source`: тот ключ у своих вещей уже значит
    «камера / галерея / пачка» (`_ADD_SOURCES` в `api/wardrobe.py`). Тело необязательное — старый
    клиент шлёт пустое, и тогда ключа `entry` в событии просто нет (не «всегда null»). Сигнальный
    довесок решения — от `ShopDecisionIn` (S-LOG)."""

    entry: ShopWardrobeEntry | None = None


class ShopWardrobeResponse(BaseModel):
    """Ответ «в гардероб» / «убрать из гардероба» (владелец 22.09).

    Состояние, а не событие: обе ручки идемпотентны, и повтор обязан вернуть ту же картинку, что
    первый вызов. `wardrobe_item_id` нужен клиенту, чтобы сразу открыть вещь в шкафу; полную
    карточку вещи сюда не кладём — её форма живёт в контракте гардероба, и вторая её копия в
    ответах магазина разъехалась бы с первой при первой же правке.
    """

    in_wardrobe: bool
    wardrobe_item_id: int | None = None
