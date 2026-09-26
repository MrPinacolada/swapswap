"""ЭКОНИКА через Admitad (программа 8725): разбор — 24-feed-ekonika.md.

Шестой магазин Admitad и первый чисто обувной с сумками и аксессуарами: женская обувь 1 213,
аксессуары 550, сумки 319 (живой фид 26.09, 2 082 оффера). Мужского и детского нет вовсе.
Отличия от прочих, каждое продиктовано фидом:

1. **Ветка по корню, но корни товарные** («Обувь», «Сумки», «Аксессуары», «Уход за обувью»), а
   не по полу: магазин женский целиком, все корни → `women`.
2. **Узел = лист дерева, и он уже называет тип вещи**: «Ботильоны», «Лоферы», «Сумка-багет»,
   «Ремень». Словарь листьев полный, атомик даёт узел; слово названия уточняет только внутри
   группы узла (базовое правило).
3. **Заголовок фида — артикул** (`<model>` = «EN00853CN-04-pink-25S»), слова живут в `<name>`
   (`attrs["name"]`), как у SELA: «женские демисезонные ботильоны EKONIKA». Для карточки из
   него снимается «женские» в начале и бренд в конце: «Демисезонные ботильоны».
4. **Кадры фида битые**: `cdn.ekonika.ru/resize/w300/upload/…` отдаёт 404 (проверено 26.09 на
   5 из 5 случайных), по тому же пути без `resize/w300/` лежит оригинал 1800×1800. Плюс первый
   кадр у всех 2 082 офферов повторён дважды под разными путями (байты одинаковые) — повтор
   снимается по имени файла.
5. **Размеры списком**: `param[Размер]` повторяется, одно значение на размер (обувь 33…45 с
   половинками, перчатки 6…8.5, кольца «XS/S», «M/L»). Один оффер → SKU на каждое значение;
   остатков по размерам нет, наличие — `available` оффера (M10).
6. **Настоящее описание товара** у всех 2 082 — показываем, как у Love Republic.
7. **Материал — в «Материал верха»** (у всех 2 082), `param[Материал]` нет: строку «Состав»
   экрана товара собирает `materials_of` отсюда, иначе там был бы только сезон.

Карточка = оффер (модель × цвет): `group_id` нет, цвет модели — отдельный оффер с другим
артикулом, и склейки цветов (D-0.38) здесь нет — у магазина она не нужна, у каждого цвета свои
кадры и свой набор размеров.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import ClassVar

from app.models.enums import SIZE_SCALE_MEMBERS, ItemSize, SizeScale
from app.shop.connectors.admitad_love_republic import clean_description
from app.shop.connectors.base import MAX_PICTURES, StoreConnector, normalize_text, tokens
from app.shop.dto import Branch, NetworkKey, NormalizedSku, Placement, RawOffer

# Обувь — вся шкала SHOE (35…46): у магазина есть и 35, и 42…45. 33 и 34 ниже шкалы — метка
# без размера.
_SHOES: dict[str, ItemSize] = {
    m.value.rsplit("_", 1)[1]: m for m in SIZE_SCALE_MEMBERS[SizeScale.SHOE]
}
# Половинка «38.5» → нижний целый (SHOE_38), как у Спортмастера и The Cultt.
_HALF_RE = re.compile(r"^(\d+)[.,]5$")
# `…/resize/w300/upload/…` → `…/upload/…` (оригинал). Любая ширина: магазин может сменить w300.
_RESIZE_RE = re.compile(r"/resize/w\d+/")
_MENS_PREFIX = "мужск"
_WOMENS = ("женский", "женская", "женские", "женское")


class AdmitadEkonikaConnector(StoreConnector):
    key: ClassVar[str] = "admitad_ekonika"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "8725"
    display_name: ClassVar[str] = "ЭКОНИКА"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True

    shoe_size_map: ClassVar[dict[str, ItemSize]] = _SHOES

    branch_roots: ClassVar[dict[str, Branch]] = {
        "обувь": "women",
        "сумки": "women",
        "аксессуары": "women",
        "уход за обувью": "women",
    }

    # Ключ — лист дерева. Значение — атомик (слово названия уточняет внутри его группы) или
    # None = не импортируем осознанно.
    category_map: ClassVar[dict[str, str | None]] = {
        # Обувь: сапоги и всё, что выше щиколотки, — ботинки; открытое летнее — сандалии.
        "Ботильоны": "FOOTWEAR_BOOTS",
        "Ботинки": "FOOTWEAR_BOOTS",
        "Челси": "FOOTWEAR_BOOTS",
        "Сапоги": "FOOTWEAR_BOOTS",
        "Полусапоги": "FOOTWEAR_BOOTS",
        "Жокейские сапоги": "FOOTWEAR_BOOTS",
        "Казаки": "FOOTWEAR_BOOTS",
        "Ботфорты": "FOOTWEAR_BOOTS",
        "Угги": "FOOTWEAR_BOOTS",
        "Чопперы": "FOOTWEAR_BOOTS",
        "Лоферы": "FOOTWEAR_SHOES",
        "Слингбэки": "FOOTWEAR_SHOES",
        "Лодочки": "FOOTWEAR_SHOES",
        "Туфли": "FOOTWEAR_SHOES",
        "Мэри-джейн": "FOOTWEAR_SHOES",
        "Балетки": "FOOTWEAR_SHOES",
        "Мокасины": "FOOTWEAR_SHOES",
        # «Полуботинки» — низкие закрытые туфли на шнуровке (оксфорды, дерби), не ботинки.
        "Полуботинки": "FOOTWEAR_SHOES",
        "Кеды": "FOOTWEAR_SNEAKERS",
        "Кроссовки": "FOOTWEAR_SNEAKERS",
        "Босоножки": "FOOTWEAR_SANDALS",
        "Сандалии": "FOOTWEAR_SANDALS",
        "Вьетнамки": "FOOTWEAR_SANDALS",
        # Сумки: всё сумка, кроме клатча. Кисет — сумка на шнурке, носится как сумка.
        "Мини-сумка": "BAGS_BAGS",
        "Сумка-багет": "BAGS_BAGS",
        "Сумка-такса": "BAGS_BAGS",
        "Шоппер": "BAGS_BAGS",
        "Сумка-боулер": "BAGS_BAGS",
        "Сумка средняя": "BAGS_BAGS",
        "Сумка через плечо": "BAGS_BAGS",
        "Сумка-тоут": "BAGS_BAGS",
        "Сумка-седло": "BAGS_BAGS",
        "Сумка-мессенджер": "BAGS_BAGS",
        "Сумка-хобо": "BAGS_BAGS",
        "Сумка-ведро": "BAGS_BAGS",
        "Сумка-саквояж": "BAGS_BAGS",
        "Большая сумка": "BAGS_BAGS",
        "Кисет": "BAGS_BAGS",
        "Клатч": "BAGS_CLUTCHES",
        # Аксессуары
        "Перчатки": "ACC_GLOVES",
        "Варежки": "ACC_GLOVES",
        "Шапка": "ACC_HATS",
        "Чепчик": "ACC_HATS",
        "Панама": "ACC_HATS",
        "Берет": "ACC_HATS",
        "Кепка": "ACC_HATS",
        "Капор": "ACC_HATS",
        "Шляпа": "ACC_HATS",
        "Шарф": "ACC_SCARVES",
        "Платок": "ACC_SCARVES",
        "Косынка": "ACC_SCARVES",
        "Палантин": "ACC_SCARVES",
        "Манишка": "ACC_SCARVES",  # вязаный воротник-шарф
        # Владелец 26.09: от магазина не берём украшения, очки, ремни (с цепями на пояс), сабо и
        # мюли. Явный None: узел виден в отчёте снятия поимённо и не уходит в очередь модератора.
        "Мюли": None,
        "Серьги": None,
        "Браслет": None,
        "Колье": None,
        "Кольцо": None,
        "Подвеска": None,
        "Брошь": None,
        "Очки": None,
        "Ремень": None,
        "Цепь на пояс": None,
        "Сабо": None,
        # Осознанно не импортируем: атомика нет и в ленте им не место (как «Для волос» и
        # «Ободки» у Love Republic).
        "Резинка для волос": None,
        "Заколка для волос": None,
        "Повязка": None,
        "Ободок": None,
        "Украшение на голову": None,
        "Брелок": None,
        "Чехол": None,
        "Визитница": None,
        "Накладка на пуговицы": None,
        "Галстук": None,
        "Косметичка": None,
        "Уход за обувью": None,
    }

    # ── ветка: магазин женский целиком ───────────────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        """Корень товарный (см. §1 шапки); мужское слово в названии всё же проверяется — дешевле,
        чем однажды показать мужскую капсулу в женской ленте (приём Love Republic)."""
        for tok in tokens(self.match_title(raw)):
            if tok.startswith(_MENS_PREFIX):
                return None
        return super().branch_of(raw)

    # ── название: слова в `<name>` ───────────────────────────────────────────────────────────
    def match_title(self, raw: RawOffer) -> str:
        """Слова — в `<name>`, заголовок фида у магазина это артикул (§3 шапки)."""
        return raw.attrs.get("name") or raw.title

    def display_title(self, raw: RawOffer) -> str:
        """«женские демисезонные ботильоны EKONIKA» → «Демисезонные ботильоны»: «женские» в
        ленте, где всё женское, — шум, а бренд карточка показывает отдельно (`vendor`)."""
        return clean_title(raw.attrs.get("name"), raw.vendor) or raw.title

    def description_of(self, raw: RawOffer) -> str | None:
        return clean_description(raw.description)

    def materials_of(self, raw: RawOffer) -> list[str]:
        """«Состав» — из `param[Материал верха]` (у магазина нет `Материал`, см. §7 шапки).
        Составное значение делится по «/»: «натуральная кожа (велюр)/натуральная кожа» →
        два материала, «шерсть 70%/кашемир 30%» → «шерсть 70%», «кашемир 30%» (как у прочих
        магазинов). Подкладка и подошва не берутся: строка выросла бы в «кожа, кожа, резина»."""
        out: list[str] = []
        for value in raw.params.get("Материал верха", []):
            for part in value.split("/"):
                part = " ".join(part.split())
                if part and part not in out:
                    out.append(part)
        return out

    # ── ключ карточки: оффер ─────────────────────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        """Оффер = модель × цвет, `group_id` в фиде нет (см. хвост шапки). Дефолтный `id:цвет`
        был бы верен, но у сумок `param[Цвет]` пуст, и ключ зависел бы от наличия параметра."""
        return raw.id

    # ── кадры ────────────────────────────────────────────────────────────────────────────────
    def gallery(self, group: list[RawOffer]) -> list[str]:
        """Оригиналы вместо битых превью `resize/w300` и без повтора первого кадра (§4 шапки).
        Повтор ловится по имени файла: у двух копий разные каталоги загрузки, байты одни."""
        out: list[str] = []
        seen: set[str] = set()
        for offer in group:
            for url in offer.pictures:
                full = full_size_picture(url)
                name = full.split("?", 1)[0].rsplit("/", 1)[-1]
                if name in seen:
                    continue
                seen.add(name)
                out.append(full)
                if len(out) >= MAX_PICTURES:
                    return out
        return out

    # ── размеры: список значений `param[Размер]` ─────────────────────────────────────────────
    def map_size(
        self, label: str, category_key: str | None, group_key: str | None
    ) -> ItemSize | None:
        """Как в базе, плюс половинка обуви → нижний целый («38.5» → SHOE_38). Только для
        шкалы SHOE: у ремней, перчаток и шапок оси размера нет (D-52), метка остаётся текстом."""
        direct = super().map_size(label, category_key, group_key)
        if direct is not None:
            return direct
        if self.size_scale_for(category_key, group_key) is not SizeScale.SHOE:
            return None
        m = _HALF_RE.match(label.strip())
        return self._size_tables[SizeScale.SHOE].get(m.group(1)) if m else None

    def build_skus(
        self, group: Iterable[RawOffer], category_key: str | None, group_key: str | None
    ) -> list[NormalizedSku]:
        """Каждое значение `param[Размер]` оффера → SKU (§5 шапки). `external_id` = id оффера +
        метка: уникальность на карточку держит `uq_shop_sku_product_external`. Остатков по
        размерам фид не даёт — наличие SKU = `available` оффера (M10)."""
        offers = list(group)
        if not offers:
            return []
        head = offers[0]
        skus: list[NormalizedSku] = []
        seen: set[str] = set()
        for value in head.params.get("Размер", []):
            label = value.strip().replace(",", ".")
            if not label or label in seen:
                continue
            seen.add(label)
            skus.append(
                NormalizedSku(
                    external_id=f"{head.id}:{label}",
                    size_label=label,
                    size=self.map_size(label, category_key, group_key),
                    stock=None,
                    price=head.price,
                    out_url=head.url,
                    available=head.available,
                )
            )
        return skus


def full_size_picture(url: str) -> str:
    """`https://cdn.ekonika.ru/resize/w300/upload/iblock/…/X_1.jpg?…` →
    `https://cdn.ekonika.ru/upload/iblock/…/X_1.jpg?…`. Адрес без сегмента не трогается."""
    return _RESIZE_RE.sub("/", url, count=1)


def clean_title(name: str | None, vendor: str | None) -> str | None:
    """«женская сумка-багет EKONIKA PREMIUM» + vendor «EKONIKA PREMIUM» → «Сумка-багет».
    Снимается только ПЕРВОЕ слово, если это «женский/-ая/-ие/-ое», и хвост, если он равен
    бренду (без учёта регистра). Пустой остаток — None: пусть заголовок будет из фида."""
    if not name:
        return None
    text = " ".join(name.split())
    head, _, rest = text.partition(" ")
    if normalize_text(head) in _WOMENS and rest:
        text = rest
    if vendor:
        brand = " ".join(vendor.split())
        if text.lower().endswith(" " + brand.lower()):
            text = text[: -len(brand) - 1].rstrip()
    if not text:
        return None
    return text[0].upper() + text[1:]
