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

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.enums import ItemSize, ShopProductStatus
from app.schemas.swipe import SignalFieldsIn, clamped_bool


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


class ShopFilters(BaseModel):
    """`GET /shop/filters?position` — источники чипов шторки фильтров (15). Считается по ACTIVE
    товарам позиции; категории — только атомики, у которых есть товары."""

    categories: list[ShopFilterCategory]
    sizes: list[ShopFilterSize]
    # Пресеты «до N ₽» (08-ui-final §2.3); `None` в конце = «любая».
    price_presets: list[int]
    stores: list[ShopFilterStore]
    only: ShopFilterOnly


class ShopFeedCard(ShopProductCard):
    """Карточка колоды `GET /shop/feed`: та же форма + служебная пометка выдачи (S-LOG).

    `explore` — карточка пришла ε-подмесом, а не по рангу. Клиент возвращает её в теле решения
    (`ShopDecisionIn.explore`), и журнал отделяет разведку от ранжированного без пересчёта на
    сервере. Только в ленте: в сохранённых и сетке магазина подмеса нет."""

    explore: bool = False


class ShopFeedPage(BaseModel):
    items: list[ShopFeedCard]
    # Непрозрачная строка; null = колода кончилась (→ экран «Открыть SWAP Даром», 11).
    next_cursor: str | None = None


class ShopOutIn(BaseModel):
    sku_id: int | None = None


class ShopOutResponse(BaseModel):
    # Партнёрская ссылка с подставленным subid (хэш сессии). Открывать в системном браузере
    # одним тапом, без шторки (D-0.22).
    url: str


class ShopDecisionIn(SignalFieldsIn):
    """Тело решения по карточке Shop: сердце, снятие сердца, скип, «в гардероб» (план ленты 25.09,
    S-LOG). Имена и типы — ровно те, что у тела свайпа Даром (`SignalFieldsIn`): `interaction_id`,
    `dwell_ms`, `photo_views`, `zoomed`, `position`, `session_seq`; плюс `explore` — карточка
    пришла ε-подмесом. Всё опционально и по доктрине «клэмп, не 422»: старый клиент шлёт пустое
    тело или не шлёт его вовсе, и действие проходит как раньше."""

    explore: bool | None = None

    @field_validator("explore", mode="before")
    @classmethod
    def _clamp_explore(cls, v: object) -> bool | None:
        return clamped_bool(v)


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


class ShopFavoriteResponse(BaseModel):
    # Сколько сохранённых ещё не просмотрено во вкладке — счётчик на сердце в баре (D-0.21).
    unseen_count: int = Field(ge=0)


#: Откуда открыт экран товара, на котором нажали «В гардероб» (мобилка: параметр роута `from`).
ShopWardrobeEntry = Literal["feed", "favorites", "store", "wardrobe"]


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
