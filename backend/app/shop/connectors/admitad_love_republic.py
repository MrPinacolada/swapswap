"""LOVE REPUBLIC через Admitad (программа 14725): разбор — 20-feeds-ostin-loverepublic.md.

Самый бедный на структуру и самый богатый на текст каталог из четырёх:

- **Пола в дереве нет вовсе** (корни товарные: ОДЕЖДА, ОБУВЬ, СУМКИ, АКСЕССУАРЫ | УКРАШЕНИЯ и
  маркетинговые НОВИНКИ / Тренды / CHOCO). Бренд женский целиком, поэтому ветка у всех карточек
  `women`, отбрасывать нечего; мужское слово в названии всё же проверяется — дешевле, чем
  однажды показать мужскую капсулу в женской ленте.
- **Атомик даёт лист дерева.** Вертикальная черта в имени узла («Платья | Комбинезоны»,
  «Корсеты | Топы») означает два наших атомика: в словаре стоит частый, второй достаётся словом
  названия. Узла в словаре нет (маркетинговые корни) — атомик ищется словом по всему лексикону,
  как у Zarina: иначе 16 карточек из «НОВИНКИ» ушли бы в очередь модератора ни за что.
- **Единственный каталог с настоящим описанием товара** (2 417 из 2 417): его показывает экран
  товара — состава и сезона в параметрах нет, параметров нет вообще.
- Одно фото, нет размеров, `vendorCode` уникален: склеивать нечего, карточка = оффер.
- **В фиде ссылка на превью 300×400** (`…/thumb/300_9999/…`), на карточке 390 pt оно мыльное.
  У CDN по тому же пути без сегмента `thumb/<w>_<h>/` лежит оригинал 900×1200 (проверено 22.09
  на 7 из 7 случайных карточек) — `gallery()` подставляет его. Другой размер в `thumb/…`
  (1000, 1200) отдаёт 404, так что это единственный путь к полному кадру.

Узел «Корсеты | Топы» (199 карточек) попал бы под стоп-слово D-0.35 по ИМЕНИ узла, хотя корсетов
там 7, а топов 192. Имя узла внесено в `allowed_node_names`; сами корсеты снимает стоп-слово по
названию («Топ-корсет на бретелях» → `корсет`).
"""

from __future__ import annotations

import re
from typing import ClassVar

from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.base import (
    CategoryResolution,
    StoreConnector,
    tokens,
)
from app.shop.dto import Branch, NetworkKey, Placement, RawOffer

_MENS_PREFIX = "мужск"
_BLANK_LINES_RE = re.compile(r"\n{2,}")
# `/thumb/300_9999/` (и любой другой размер) в пути картинки → оригинал по тому же пути.
_THUMB_SEGMENT_RE = re.compile(r"/thumb/\d+_\d+/")
# Описания у магазина короткие (строка на свойство), но обрезка нужна: колонка 2000, а фид чужой.
MAX_DESCRIPTION = 1500


class AdmitadLoveRepublicConnector(StoreConnector):
    key: ClassVar[str] = "admitad_love_republic"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "14725"
    display_name: ClassVar[str] = "LOVE REPUBLIC"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = False

    allowed_node_names: ClassVar[frozenset[str]] = frozenset({"Корсеты | Топы"})

    category_map: ClassVar[dict[str, str | None]] = {
        # Одежда
        "Платья | Комбинезоны": "DRESSES_DRESSES",  # «комбинезон» / «сарафан» уточняют
        "Комбинезоны": "DRESSES_JUMPSUITS",
        "Брюки": "BOTTOMS_PANTS",
        "Джинсы": "BOTTOMS_JEANS",
        "Юбки": "BOTTOMS_SKIRTS",
        "Шорты": "BOTTOMS_SHORTS",
        "Корсеты | Топы": "TOPS_TOPS",  # «майка», «футболка» уточняют внутри группы
        "Блузки | Рубашки": "TOPS_SHIRTS",
        "Футболки | Лонгсливы": "TOPS_TSHIRTS",
        "Джемперы и свитеры": "TOPS_SWEATERS",
        "Кардиганы": "TOPS_SWEATERS",
        "Водолазки": "TOPS_SWEATERS",
        "Толстовки": "TOPS_HOODIES",
        "Трикотаж": "TOPS",  # узел-родитель: атомик только по слову названия
        # Верхняя одежда. «Жакеты | Жилеты» — частый атомик жакет (48 карточек), жилет уточняет
        # словом названия. До 22.09 узел стоял группой `OUTERWEAR`: своего атомика у жакета не
        # было (D-0.17), и все 48 уходили в очередь модератора.
        "Верхняя одежда": "OUTERWEAR",
        "Куртки": "OUTERWEAR_JACKETS",
        "Тренчи | плащи": "OUTERWEAR_RAINCOATS",
        "Жилеты": "OUTERWEAR_VESTS",
        "Жакеты | Жилеты": "OUTERWEAR_BLAZERS",
        # Обувь и сумки — корни дерева, лист совпадает с корнем.
        "ОБУВЬ": "FOOTWEAR",  # лоферы / ботинки / кеды / босоножки — по слову названия
        "СУМКИ": "BAGS_BAGS",
        # Аксессуары и украшения
        "Головные уборы": "ACC_HATS",
        "Шапки": "ACC_HATS",
        "Шапки, перчатки, шарфы": "ACCESSORIES",
        "Платки | Шарфы": "ACC_SCARVES",
        "Платки и шарфы": "ACC_SCARVES",
        "Шарфы и платки": "ACC_SCARVES",
        "Платки": "ACC_SCARVES",
        "Перчатки | Варежки": "ACC_GLOVES",
        "Ремни и пояса": "ACC_BELTS",
        "Ремни": "ACC_BELTS",
        "Очки": "ACC_GLASSES",
        "УКРАШЕНИЯ": "ACC_JEWELRY",
        "АКСЕССУАРЫ | УКРАШЕНИЯ": "ACCESSORIES",
        "Серьги": "ACC_JEWELRY",
        "Шейные украшения": "ACC_JEWELRY",
        "Браслеты": "ACC_JEWELRY",
        "Кольца": "ACC_JEWELRY",
        "Кольца и браслеты": "ACC_JEWELRY",
        "Броши": "ACC_JEWELRY",
        "Носки и колготки": "UNDER_TIGHTS",
        # Осознанно не импортируем.
        "Для волос": None,
        "Ободки": None,
        "BEAUTY": None,
    }

    def gallery(self, group: list[RawOffer]) -> list[str]:
        """Кадры карточки — оригиналы вместо превью 300×400 из фида (см. шапку модуля)."""
        return [full_size_picture(url) for url in super().gallery(group)]

    def branch_of(self, raw: RawOffer) -> Branch | None:
        for tok in tokens(raw.title):
            if tok.startswith(_MENS_PREFIX):
                return None
        return "women"

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Узел сильнее, но неизвестный узел (маркетинговый корень) не тупик: атомик ищется
        словом названия по всему лексикону, и тогда решение модератора по узлу такую карточку
        не переклеивает (`node_category_key` остаётся None)."""
        node = self.node_key(raw)
        if node is not None and node in self._category_map:
            return self.resolution_for(self._category_map[node], raw.title)
        atomic = self.atomic_from_title(raw.title)
        if atomic is None:
            return CategoryResolution(None, None, None, False)
        return CategoryResolution(atomic, ATOMIC_TO_GROUP[atomic], None, False)

    def description_of(self, raw: RawOffer) -> str | None:
        """Описание фида как есть, построчно: у магазина это список свойств («Кружево гипюр»,
        «Длина миди»), а не маркетинговая болванка, поэтому экран товара показывает его вместо
        блока «Состав и сезон»."""
        return clean_description(raw.description)


def clean_description(text: str | None) -> str | None:
    """Обрезанные пробелы построчно, пустые строки схлопнуты, длина под колонку."""
    if not text:
        return None
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    cleaned = _BLANK_LINES_RE.sub("\n", "\n".join(lines)).strip()
    if not cleaned:
        return None
    return cleaned[:MAX_DESCRIPTION].rstrip()


def full_size_picture(url: str) -> str:
    """`…/upload/images/64492/thumb/300_9999/644928041_50_0.jpg` →
    `…/upload/images/64492/644928041_50_0.jpg`. Адрес без сегмента `thumb/…` не трогается."""
    return _THUMB_SEGMENT_RE.sub("/", url, count=1)
