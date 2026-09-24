"""Finn Flare через Admitad (программа 115422): корень «Женщинам» (и «Детям», когда появится).

Словарь узлов — 19-feed-mapping.md §3.3 и §6, по именам листов дерева фида
(`tests/fixtures/shop/admitad_apparel.xml`). Узлы с объёмом, но без атомика («Жакеты», «Костюмы
и комплекты», «Спортивная одежда», «Горнолыжная одежда») в словаре НЕТ намеренно: они уходят в
очередь модератора как `unmapped`, решение о новых атомиках за владельцем (D-0.17). Узлы без
атомика и без смысла для ленты (зонты, лямки, ключницы) помечены `None` = не импортируем.
Белье, купальники, термобельё словарём не описываются: их снимает `is_excluded` раньше (D-0.35).

Карточка = `group_id` × `param[Цвет]`; размеры из `param[Размер]` с остатком `count`.
"""

from __future__ import annotations

from typing import ClassVar

from app.models.enums import ItemSize
from app.shop.connectors.base import StoreConnector
from app.shop.dto import NetworkKey, Placement

_APPAREL: dict[str, ItemSize] = {
    # буквенная сетка магазина → наша числовая (D-0.36, таблица коннектора)
    "XS": ItemSize.APPAREL_42,
    "S": ItemSize.APPAREL_44,
    "M": ItemSize.APPAREL_46,
    "L": ItemSize.APPAREL_48,
    "XL": ItemSize.APPAREL_50,
    "2XL": ItemSize.APPAREL_52,
    "XXL": ItemSize.APPAREL_52,
    "3XL": ItemSize.APPAREL_54,
    "XXXL": ItemSize.APPAREL_54,
    # числовые 40…56 напрямую (58 и выше, «One Size», «XS/S», «35-37» остаются меткой без size)
    **{str(n): ItemSize(f"APPAREL_{n}") for n in range(40, 58, 2)},
}

_SHOES: dict[str, ItemSize] = {str(n): ItemSize(f"SHOE_{n}") for n in range(36, 42)}


class AdmitadFinnFlareConnector(StoreConnector):
    key: ClassVar[str] = "admitad_finn_flare"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "115422"
    display_name: ClassVar[str] = "Finn Flare"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True

    category_map: ClassVar[dict[str, str | None]] = {
        # Одежда
        "Джемперы, свитеры, кардиганы": "TOPS_SWEATERS",
        "Водолазки": "TOPS_SWEATERS",  # владелец 21.09: по месту в TOPS_SWEATERS
        "Футболки и лонгсливы": "TOPS_TSHIRTS",
        "Футболки": "TOPS_TSHIRTS",  # Размеры SIZE+
        "Поло": "TOPS_TSHIRTS",  # владелец 21.09: по месту в TOPS_TSHIRTS
        "Блузки и рубашки": "TOPS_SHIRTS",
        "Толстовки": "TOPS_HOODIES",
        "Майки и топы": "TOPS_TOPS",  # «майка» в названии уточняет в TOPS_TSHIRTS
        "Джинсы": "BOTTOMS_JEANS",
        "Брюки": "BOTTOMS_PANTS",
        "Юбки": "BOTTOMS_SKIRTS",
        "Шорты": "BOTTOMS_SHORTS",
        "Легинсы": "BOTTOMS_LEGGINGS",
        "Платья и сарафаны": "DRESSES_DRESSES",  # «сарафан» → DRESSES_SUNDRESSES
        "Комбинезоны": "DRESSES_JUMPSUITS",
        "Жилеты": "OUTERWEAR_VESTS",
        # Верхняя одежда
        "Куртки": "OUTERWEAR_JACKETS",
        "Джинсовые куртки": "OUTERWEAR_JACKETS",
        "Пальто": "OUTERWEAR_COATS",
        "Утепленные пальто": "OUTERWEAR_COATS",
        "Пальто и полупальто": "OUTERWEAR_COATS",  # Размеры SIZE+
        "Пуховики и пуховые пальто": "OUTERWEAR_PUFFERS",
        "Ветровки": "OUTERWEAR_RAINCOATS",
        "Плащи": "OUTERWEAR_RAINCOATS",
        "Утепленные жилеты": "OUTERWEAR_VESTS",
        # Обувь
        "Кеды и кроссовки": "FOOTWEAR_SNEAKERS",
        "Ботинки": "FOOTWEAR_BOOTS",
        "Сапоги": "FOOTWEAR_BOOTS",
        "Туфли и лоферы": "FOOTWEAR_SHOES",
        # Аксессуары
        "Сумки и рюкзаки": "BAGS_BAGS",  # «рюкзак» → BAGS_BACKPACKS
        "Кошельки": "BAGS_CLUTCHES",
        "Шапки": "ACC_HATS",
        "Кепки и бейсболки": "ACC_HATS",
        "Панамы и шляпы": "ACC_HATS",
        "Шарфы и платки": "ACC_SCARVES",
        "Перчатки и варежки": "ACC_GLOVES",
        "Очки и футляры": "ACC_GLASSES",
        "Украшения": "ACC_JEWELRY",
        "Носки и колготки": "UNDER_TIGHTS",  # носки снимает стоп-слово, колготки остаются
        # осознанно не импортируем: атомика нет и в ленте им не место
        "Зонты": None,
        "Лямки для куртки": None,
        "Ключницы": None,
    }

    size_map: ClassVar[dict[str, ItemSize]] = _APPAREL
    shoe_size_map: ClassVar[dict[str, ItemSize]] = _SHOES
