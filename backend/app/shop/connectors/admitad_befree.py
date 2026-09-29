"""befree через Admitad (программа 28532): разбор — 26-feed-befree.md.

Восьмой магазин Admitad: молодёжная женская и мужская одежда, живой фид 29.09 — 6 096 офферов,
3 779 моделей. Отличия от прочих, каждое продиктовано фидом:

1. **Дерево плоское**: 97 узлов без общего корня («Джинсы», «Футболки», «Украшения»…), пол — в
   `param[Пол]` (female / male). Мужское отсекается по параметру и по слову «мужские» в узле.
2. **Размер в фиде один на цвет, и это не набор**: у джинсов Mom15 на сайте 2XS…2XL, в фиде —
   «2XS». Размеры поэтому не берём совсем (`has_sizes = False`, как у магазина без размеров):
   на карточке «Размеры на сайте магазина», фильтр «Мой размер» такие вещи не прячет (D-162).
   Иначе фильтр прятал бы вещь от всех, кроме случайного первого размера.
3. **Оффер = модель × код цвета** (`id` = «Mom15/103»: артикул / код цвета) — он и ключ карточки.
4. **Категория из слова названия, узел — запасной** (`title_first`): узлы по типу, но широкие
   («Джемперы» — это и футболки, и жилеты; «Блузки» — и топы), названия чистые.
5. **Кадры 400 px** (`/rest/V1/images/400/…`) — превью. Тот же CDN режет 1024 (1024×1536): его и
   берём (`full_size_picture`). 1600 тоже есть, но втрое тяжелее при том же качестве карточки.
6. **Описание настоящее**, списком через «- » — показываем, как у Love Republic.

Не берём (узлы `None`): перчатки, ремни, шопперы, поясные сумки, рюкзаки (владелец 29.09);
бельё, купальники, носки, колготки — D-0.35 / D-0.43; украшения,
аксессуары для волос, «Товары для дома», косметика, канцелярия, наушники; домашняя одежда и
спортивные узлы — как у SELA (владелец 23.09: «спорт не берём», домашнее без пижам — мимо).
"""

from __future__ import annotations

import re
from typing import ClassVar

from app.shop.connectors.admitad_love_republic import clean_description
from app.shop.connectors.base import MAX_PICTURES, StoreConnector, normalize_text, tokens
from app.shop.dto import Branch, NetworkKey, Placement, RawOffer

_MALE = frozenset({"male", "men", "мужской", "мужское"})
_MENS_PREFIX = "мужск"
# `…/rest/V1/images/400/product/…` → ширина 1024 (§5 шапки). Любая ширина в фиде.
_WIDTH_RE = re.compile(r"/rest/V1/images/\d+/")
_FULL_WIDTH = "/rest/V1/images/1024/"


class AdmitadBefreeConnector(StoreConnector):
    key: ClassVar[str] = "admitad_befree"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "28532"
    display_name: ClassVar[str] = "befree"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = False  # §2 шапки
    title_first: ClassVar[bool] = True  # §4 шапки

    # «Кросс-боди» — сумки; стоп-слово «боди» в имени узла сняло бы их целиком.
    allowed_node_names: ClassVar[frozenset[str]] = frozenset({"Кросс-боди"})

    # Ключ — узел (дерево плоское, узел = корень). Значение — атомик узла или None.
    category_map: ClassVar[dict[str, str | None]] = {
        # Верх
        "Футболки": "TOPS_TSHIRTS",
        "Лонгсливы": "TOPS_TSHIRTS",
        "Поло": "TOPS_TSHIRTS",
        "Майки": "TOPS_TSHIRTS",  # «топ» → TOPS_TOPS словом
        "Топы": "TOPS_TOPS",
        "Блузки": "TOPS_SHIRTS",
        "Рубашки": "TOPS_SHIRTS",
        "Джемперы": "TOPS_SWEATERS",
        "Свитеры": "TOPS_SWEATERS",
        "Кардиганы": "TOPS_SWEATERS",
        "Водолазки": "TOPS_SWEATERS",
        "Толстовки": "TOPS_HOODIES",
        "Свитшоты": "TOPS_HOODIES",
        "Худи": "TOPS_HOODIES",
        # Низ
        "Джинсы": "BOTTOMS_JEANS",
        "Брюки": "BOTTOMS_PANTS",
        "Кюлоты": "BOTTOMS_PANTS",
        "Шорты": "BOTTOMS_SHORTS",
        "Юбки": "BOTTOMS_SKIRTS",
        "Леггинсы": "BOTTOMS_LEGGINGS",
        # Платья
        "Платья": "DRESSES_DRESSES",
        # Верхняя одежда
        "Куртки": "OUTERWEAR_JACKETS",
        "Бомберы": "OUTERWEAR_JACKETS",
        "Джинсовые куртки": "OUTERWEAR_JACKETS",
        "Пальто": "OUTERWEAR_COATS",
        "Шубы и дубленки": "OUTERWEAR_COATS",
        "Пуховики": "OUTERWEAR_PUFFERS",
        "Парки": "OUTERWEAR_PUFFERS",
        "Плащи и тренчи": "OUTERWEAR_RAINCOATS",
        "Ветровки": "OUTERWEAR_RAINCOATS",
        "Пиджаки и жакеты": "OUTERWEAR_BLAZERS",
        "Жилеты": "OUTERWEAR_VESTS",
        "Утепленные жилеты": "OUTERWEAR_VESTS",
        "Трикотажные жилеты": "OUTERWEAR_VESTS",
        # Обувь
        "Ботинки и сапоги": "FOOTWEAR_BOOTS",
        "Кроссовки и кеды": "FOOTWEAR_SNEAKERS",
        "Туфли и балетки": "FOOTWEAR_SHOES",
        "Мюли и босоножки": "FOOTWEAR_SANDALS",
        # Сумки и аксессуары одежды
        "Сумки": "BAGS_BAGS",
        "Кросс-боди": "BAGS_BAGS",
        "Шапки": "ACC_HATS",
        "Кепки": "ACC_HATS",
        "Панамы": "ACC_HATS",
        "Балаклавы": "ACC_HATS",
        "Шарфы и платки": "ACC_SCARVES",
        "Шарфы": "ACC_SCARVES",
        # Не берём (шапка модуля)
        "Перчатки": None,  # владелец 29.09 — и ремни, шопперы, поясные сумки, рюкзаки
        "Ремни": None,
        "Шопперы": None,
        "Поясные сумки": None,
        "Рюкзаки": None,
        "Бюстгальтеры": None,
        "Трусы": None,
        "Боди": None,
        "Плавки": None,
        "Лифы купальные": None,
        "Слитные купальники": None,
        "Носки": None,
        "Колготки": None,
        "Украшения": None,
        "Очки": None,
        "Аксессуары": None,  # брелоки, наборы, игрушки
        "Аксессуары для волос": None,
        "Повязки": None,
        "Товары для дома": None,
        "Косметика": None,
        "Канцелярия": None,
        "Наушники": None,
        "Домашние блузки": None,
        "Домашние брюки": None,
        "Домашние майки": None,
        "Домашние платья": None,
        "Домашние толстовки": None,
        "Домашние футболки": None,
        "Домашние шорты": None,
        "Спортивные брюки": None,
        "Спортивные лонгсливы": None,
        "Спортивные толстовки": None,
        "Спортивные топы": None,
        "Спортивные шорты": None,
    }

    # Слова названий магазина, которых нет в общем лексиконе.
    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {
        "BOTTOMS_SHORTS": ("джортсы", "бриджи"),
        "BOTTOMS_LEGGINGS": ("велосипедки",),  # как у SELA
        "BOTTOMS_PANTS": ("капри",),
        "TOPS_HOODIES": ("олимпийка", "олимпийки"),
        "TOPS_SWEATERS": ("болеро", "кейп"),
        "ACC_HATS": ("кепи", "чепчик", "докер", "балаклава", "балаклавы"),
        "ACC_SCARVES": ("косынка", "косынки"),
    }
    # Галстуки лежат в «Шарфах и платках»: не наш ассортимент (как у ЭКОНИКИ и SELA).
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset({"галстук", "галстуки"})

    # ── ветка: пол по параметру, дерево плоское ─────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        if not raw.category_path:
            return None
        if normalize_text(raw.param("Пол") or "") in _MALE:
            return None
        if any(tok.startswith(_MENS_PREFIX) for tok in tokens(raw.category_path[-1])):
            return None
        return "women"

    # ── ключ карточки: оффер = модель × код цвета ───────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        return raw.id

    # ── что показываем ──────────────────────────────────────────────────────────────────────
    def display_title(self, raw: RawOffer) -> str:
        """У части офферов `<model>` строчный («футболка базовая плотная»), а `<name>` —
        с заглавной: берём `<name>`, и первую букву поднимаем в любом случае."""
        title = raw.attrs.get("name") or raw.title
        return title[:1].upper() + title[1:]

    def description_of(self, raw: RawOffer) -> str | None:
        return clean_description(raw.description)

    def gallery(self, group: list[RawOffer]) -> list[str]:
        """Кадры 1024 вместо превью 400 (§5 шапки), без повторов, не больше `MAX_PICTURES`."""
        out: list[str] = []
        for offer in group:
            for url in offer.pictures:
                full = full_size_picture(url)
                if full not in out:
                    out.append(full)
                    if len(out) >= MAX_PICTURES:
                        return out
        return out


def full_size_picture(url: str) -> str:
    """`https://imgcdn.befree.ru/rest/V1/images/400/product/images/X/X_1.jpg` → ширина 1024.
    Адрес без сегмента ширины не трогается."""
    return _WIDTH_RE.sub(_FULL_WIDTH, url, count=1)
