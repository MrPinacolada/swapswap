"""2MOOD через Admitad (программа 77078): разбор — 27-feed-2mood.md.

Девятый магазин Admitad: женская одежда, обувь и аксессуары, живой фид 05.10 — 4 126 офферов на
860 моделей. Мужского и детского нет. Отличия от прочих, каждое продиктовано фидом:

1. **Оффер = размер, `group_id` = модель × цвет.** Внутри группы одни название, цвет, кадры,
   цена и страница товара (проверено на всех 860) — группа и есть карточка.
2. **`<model>` — это размер** («S», «38», «26/32»), название живёт в `<name>` (`attrs["name"]`).
   Хвост «2MOOD» в названии снимается: бренд карточка показывает отдельно.
3. **Параметры по-своему**: «Цвет товара», «Основной материал», `size`, остаток — параметром
   «Остаток товара», а не `<count>`. Коннектор дописывает к офферу привычные имена
   (`with_own_params`), исходные остаются; остаток 0 — не в наличии, как `<count>` у адаптера.
4. **Узлы с подузлами по материалу** («Брюки / Хлопок», «Платья / Хлопок»): имя листа неоднозначно,
   поэтому ключ узла — путь целиком, а незнакомый подузел берёт решение ближайшего известного
   предка (как у SELA). Узлы широкие («Юбки и шорты», «Трикотаж», «Комплекты»), названия чистые:
   **категория из слова названия, узел — запасной** (`title_first`).
5. **Кадр в фиде один** (`<picture>`), второй — в `param[adpicture]` у 2 713 офферов из 4 126
   (у остальных он совпадает с первым или его нет). Берём оба, адрес второго приводится к
   виду первого.
6. **Размеры**: буквы XXS…XL по стандартной таблице (40…50, как у Gate31); обувь 35…41 с
   половинками (половинка → нижний целый); джинсы и денимные шорты «26/32» / «26» — обхват
   талии в дюймах, нашей шкалой по правилу Gate31 (два W — один шаг), сошедшиеся склеиваются;
   «OS» — метка без размера.
7. **Описание настоящее** у всех — показываем, как у Love Republic.

Не берём: «Косметику», «Нижнее белье», «Носки и гольфы», «Спортивную одежду» (владелец 23.09:
спорт не берём); перчатки, митенки, ремни (владелец 29.09) — словом, они лежат в «Кожаных» и
«Теплых аксессуарах» вместе с сумками и шапками; повязки на голову, термобутылки, пропитку для
обуви. Боди — общим правилом D-0.35 (исключение владелец сделал только для Gate31).
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from typing import ClassVar

from app.models.enums import SIZE_SCALE_MEMBERS, ItemSize, SizeScale
from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.admitad_gate31 import jeans_size
from app.shop.connectors.admitad_love_republic import clean_description
from app.shop.connectors.base import CategoryResolution, StoreConnector, normalize_text, tokens
from app.shop.dto import Branch, NetworkKey, NormalizedProduct, NormalizedSku, Placement, RawOffer
from app.shop.networks.base import parse_int

# Стандартная таблица (магазин свою в фид не отдаёт, сайт с нашей сети недоступен — §6 разбора).
_APPAREL: dict[str, ItemSize] = {
    "XXS": ItemSize.APPAREL_40,
    "XS": ItemSize.APPAREL_42,
    "S": ItemSize.APPAREL_44,
    "M": ItemSize.APPAREL_46,
    "L": ItemSize.APPAREL_48,
    "XL": ItemSize.APPAREL_50,
    "XXL": ItemSize.APPAREL_52,
}
_SHOES: dict[str, ItemSize] = {
    m.value.rsplit("_", 1)[1]: m for m in SIZE_SCALE_MEMBERS[SizeScale.SHOE]
}
_HALF_RE = re.compile(r"^(\d+)[.,]5$")
# «26/32» (талия / длина) или «26» — джинсы и денимные шорты. Талия в дюймах 22…36: русские
# размеры одежды начинаются с 38, путаницы нет.
_WAIST_RE = re.compile(r"^(\d{2})(?:/\d{2})?$")
_SIZE_ORDER: dict[ItemSize, int] = {s: i for i, s in enumerate(ItemSize)}

# Имя параметра фида → имя, которое читает общая нормализация.
_PARAM_ALIASES: dict[str, str] = {
    "size": "Размер",
    "Цвет товара": "Цвет",
    "Основной материал": "Материал",
}
# Хвост бренда в названии («Платье миди 2mood»). Снимается без регэкспа: `\s+2mood$` на сыром
# названии из фида — квадратичный (40 тыс. пробелов = 2,4 с, ×4 на удвоение) и вешал основной
# воркер на снятии (security HR5 2026-10-19, M-2; тот же класс, что M-2 SELA 24.09).
_BRAND_TAIL = " 2mood"
_MENS_PREFIX = "мужск"


class Admitad2MoodConnector(StoreConnector):
    key: ClassVar[str] = "admitad_2mood"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "77078"
    display_name: ClassVar[str] = "2MOOD"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True
    title_first: ClassVar[bool] = True  # §4 шапки

    size_map: ClassVar[dict[str, ItemSize]] = _APPAREL
    shoe_size_map: ClassVar[dict[str, ItemSize]] = _SHOES

    # Корни товарные, магазин женский целиком. «Косметика» — тоже корень: узел помечен `None`,
    # чтобы отчёт снятия показывал её поимённо, а не терял в «ветке».
    branch_roots: ClassVar[dict[str, Branch]] = {
        "одежда": "women",
        "обувь": "women",
        "аксессуары": "women",
        "деним": "women",
        "косметика": "women",
    }
    # «Майки, боди и топы» — топы и майки; стоп-слово «боди» в имени узла сняло бы их целиком.
    # Сами боди снимает стоп-слово в названии.
    allowed_node_names: ClassVar[frozenset[str]] = frozenset({"Майки, боди и топы", "Боди и топы"})

    # Ключ — путь узла целиком (§4 шапки). Значение — атомик узла (слово названия перебивает его),
    # ключ группы (атомик только из названия) или None = не импортируем.
    category_map: ClassVar[dict[str, str | None]] = {
        "Одежда / Верхняя одежда": "OUTERWEAR_JACKETS",
        "Одежда / Верхняя одежда / Куртки": "OUTERWEAR_JACKETS",
        "Одежда / Верхняя одежда / Кожа и экокожа": "OUTERWEAR_JACKETS",
        "Одежда / Верхняя одежда / Плащи и тренчи": "OUTERWEAR_RAINCOATS",
        "Одежда / Трикотаж": "TOPS_SWEATERS",
        "Одежда / Трикотаж / Лонгсливы и водолазки": "TOPS_TSHIRTS",
        "Одежда / Брюки": "BOTTOMS_PANTS",  # и подузлы по материалу
        "Одежда / Рубашки и блузы": "TOPS_SHIRTS",
        "Одежда / Джинсы": "BOTTOMS_JEANS",
        "Деним": "BOTTOMS_JEANS",
        "Одежда / Жакеты и жилеты": "OUTERWEAR_BLAZERS",
        "Одежда / Платья": "DRESSES_DRESSES",
        "Одежда / Футболки и лонгсливы": "TOPS_TSHIRTS",
        "Одежда / Майки, боди и топы": "TOPS_TOPS",
        "Одежда / Поло": "TOPS_TSHIRTS",
        "Одежда / Комплекты": "TOPS",  # вещи комплекта по отдельности: анорак, блуза, худи
        "Одежда / Юбки и шорты": "BOTTOMS_SKIRTS",  # «шорты», «бермуды» — словом
        "Одежда / Худи и свитшоты": "TOPS_HOODIES",
        "Обувь": "FOOTWEAR",
        "Обувь / Сапоги и ботильоны": "FOOTWEAR_BOOTS",
        "Обувь / Ботинки": "FOOTWEAR_BOOTS",
        "Обувь / Лоферы и мокасины": "FOOTWEAR_SHOES",
        "Обувь / Балетки": "FOOTWEAR_SHOES",
        "Обувь / Туфли и босоножки": "FOOTWEAR_SHOES",
        "Обувь / Кроссовки и кеды": "FOOTWEAR_SNEAKERS",
        "Обувь / Сандалии и мюли": None,  # владелец 06.10
        # Сумки, а с ними перчатки и ремни — их снимает слово (шапка модуля).
        "Аксессуары / Кожаные": "BAGS_BAGS",
        "Аксессуары / Теплые аксессуары": None,  # владелец 06.10
        "Аксессуары / Прочие": None,  # владелец 06.10
        # Не берём (шапка модуля).
        "Одежда / Спортивная одежда": None,
        "Одежда / Нижнее белье": None,
        "Аксессуары / Носки и гольфы": None,
        "Косметика": None,
    }

    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {
        "BOTTOMS_SHORTS": ("бермуды",),
        "BOTTOMS_PANTS": ("капри",),  # как у befree
        "ACC_HATS": ("капор",),
        # Манишка у магазина — меховой воротник-шарф (как у ЭКОНИКИ), а не накладная грудка.
        "ACC_SCARVES": ("косынка", "косынки", "манишка", "манишки"),
        "OUTERWEAR_BLAZERS": ("кейп",),  # атласная накидка в «Жакетах и жилетах»
    }
    # Перчатки, митенки, ремни, шопперы, поясные сумки, рюкзаки — владелец 29.09; повязки на
    # голову — аксессуар для волос; гольфы — носки; термобутылка и пропитка — не одежда.
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset(
        {
            "перчатки",
            "митенки",
            "варежки",
            "ремень",
            "ремни",
            "шоппер",
            "шопер",
            "рюкзак",
            "рюкзаки",
            "поясная",
            "поясные",
            "повязка",
            "повязки",
            "гольфы",
            "термобутылка",
            "пропитка",
            "косметичка",
        }
    )

    # ── ветка: магазин женский целиком ───────────────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        """Мужское слово в названии всё же проверяется (приём ЭКОНИКИ): дешевле, чем однажды
        показать мужскую капсулу в женской ленте."""
        if any(tok.startswith(_MENS_PREFIX) for tok in tokens(self.match_title(raw))):
            return None
        return super().branch_of(raw)

    # ── название: `<model>` у магазина — размер ──────────────────────────────────────────────
    def match_title(self, raw: RawOffer) -> str:
        return raw.attrs.get("name") or raw.title

    def display_title(self, raw: RawOffer) -> str:
        title = " ".join(self.match_title(raw).split())  # линейно, схлопывает пробельные полосы
        if title.lower().endswith(_BRAND_TAIL):
            title = title[: -len(_BRAND_TAIL)].rstrip()
        return title[:1].upper() + title[1:] if title else raw.title

    def description_of(self, raw: RawOffer) -> str | None:
        return clean_description(raw.description)

    # ── узел: путь целиком, незнакомый подузел — по ближайшему предку ───────────────────────
    def node_key(self, raw: RawOffer) -> str | None:
        if not raw.category_path:
            return raw.category_id
        path = [normalize_text(n) for n in raw.category_path]
        for end in range(len(path), 0, -1):
            key = " / ".join(path[:end])
            if key in self._category_map:
                return key
        return " / ".join(path)

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Как в базе, но «Халат» в узле с атомиком — вещь узла, а не домашняя одежда: у
        магазина халат лежит в «Платьях» (тип товара «платье-халат»), а домашней линии нет."""
        resolved = super().resolve_category(raw)
        node_atomic = resolved.node_category_key
        if resolved.category_key == "UNDER_SLEEPWEAR" and node_atomic is not None:
            return CategoryResolution(node_atomic, ATOMIC_TO_GROUP[node_atomic], node_atomic, False)
        return resolved

    # ── ключ карточки: модель × цвет ─────────────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        """`group_id` уже модель × цвет (§1 шапки): цвет в ключ не дописывается, иначе ключ
        менялся бы от переименования цвета магазином."""
        return raw.group_key or raw.id

    # ── параметры, остаток и второй кадр ─────────────────────────────────────────────────────
    def normalize(self, group: list[RawOffer]) -> NormalizedProduct:
        return super().normalize([with_own_params(o) for o in group])

    # ── размеры ──────────────────────────────────────────────────────────────────────────────
    def map_size(
        self, label: str, category_key: str | None, group_key: str | None
    ) -> ItemSize | None:
        """Как в базе, плюс половинка обуви → нижний целый («38,5» → SHOE_38)."""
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
        """Как в базе, но талия «26/32» / «26» получает наш размер и метку «42» (§6 шапки).
        Сошедшиеся в один размер — один SKU, в наличии побеждает доступный; склеенные идут по
        шкале после прочих."""
        skus = super().build_skus(group, category_key, group_key)
        if self.size_scale_for(category_key, group_key) is not SizeScale.APPAREL:
            return skus
        plain: list[NormalizedSku] = []
        waist: dict[ItemSize, NormalizedSku] = {}
        for sku in skus:
            size = waist_size(sku.size_label)
            if size is None:
                plain.append(sku)
                continue
            mapped = dataclasses.replace(sku, size_label=size.value.rsplit("_", 1)[1], size=size)
            held = waist.get(size)
            if held is None or (mapped.available and not held.available):
                waist[size] = mapped
        return plain + [sku for _, sku in sorted(waist.items(), key=lambda kv: _SIZE_ORDER[kv[0]])]


def waist_size(label: str) -> ItemSize | None:
    """«26/32» или «26» → APPAREL_42 по правилу Gate31 (`jeans_size`); не талия — None."""
    m = _WAIST_RE.match(label.strip())
    if not m or not 22 <= int(m.group(1)) <= 36:
        return None
    return jeans_size(f"W{m.group(1)}")


def ad_picture(url: str | None) -> str | None:
    """`https://www.2moodstore.com//upload/…` → `https://2moodstore.com/upload/…`: тот же файл,
    что `<picture>` пишет без `www.` и без двойного слэша; иначе повтор кадра не отсечь."""
    if not url:
        return None
    url = url.strip()
    scheme, sep, rest = url.partition("://")
    if not sep:
        return None
    rest = re.sub(r"/{2,}", "/", rest)
    if rest.startswith("www."):
        rest = rest[4:]
    return f"{scheme}://{rest}"


def with_own_params(raw: RawOffer) -> RawOffer:
    """Оффер с привычными именами параметров (§3 шапки), остатком из «Остаток товара» и вторым
    кадром из `adpicture` (§5). Исходные параметры остаются; русское имя, если магазин начнёт
    отдавать его сам, не перетирается."""
    params = dict(raw.params)
    for src, dst in _PARAM_ALIASES.items():
        if src in params and dst not in params:
            params[dst] = params[src]
    stock = raw.stock
    left = (raw.param("Остаток товара") or "").strip()
    if stock is None:
        # `str.isdigit()` истинен для «²» и «①», а `int()` на них (и на строке длиннее 4300 цифр)
        # бросает — один кривой параметр ронял снятие всего магазина (HR5 2026-10-19, L-1).
        stock = parse_int(left) if left else None
    available = raw.available and (stock is None or stock > 0)
    pictures = list(raw.pictures)
    extra = ad_picture(raw.param("adpicture"))
    if extra and extra not in pictures:
        pictures.append(extra)
    return dataclasses.replace(
        raw, params=params, stock=stock, available=available, pictures=pictures
    )
