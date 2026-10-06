"""Gloria Jeans через Admitad (программа 197406): разбор — 28-feed-gloria-jeans.md.

Десятый магазин Admitad и первый с РЕГИОНАЛЬНЫМИ фидами: в `feeds_info` программы восемь фидов
(«фо сибириский», «фо южный», …, «москва и МО»), по 5 100–5 400 офферов, наборы офферов
расходятся до ~1 900 id. Берём один — «москва и МО» (`feed_names`): самая большая аудитория;
`products_xml_link` — это Сибирь. Выбор — открытый вопрос владельцу (см. доку).

Отличия от прочих, каждое продиктовано фидом:

1. **Дерево глубокое и с полом в каждом имени** («Каталог / Подростки / Девочки-подростки /
   Брюки для девочек-подростков / Широкие брюки для девочек-подростков»), в дереве 1 138 узлов.
   Ключ узла — подпуть после корня и сегмента с именами БЕЗ пола (`type_name`: «Женские брюки»,
   «Брюки для девочек» и «Брюки для девочек-подростков» → «брюки»), разрешение по убывающим
   префиксам, как у SELA: «брюки / широкие брюки» наследует «брюки». Словарь один на все ветки,
   детская получает перевод (`kids_resolution`, D-0.40). Узел для CRM — `categoryId` (уникален с
   учётом ветки).
2. **Ветка — по сегменту дерева**: «Женщины» и «Девушки и парни / Девушки» (взрослая линейка) →
   `women`; «Подростки / Девочки-подростки», «Подростки / Мальчики-подростки», «Дети / Девочки»,
   «Дети / Мальчики» → `kids` с полом вещи; «Мужчины», «Парни», «Дом», «Косметика» — мимо.
   Подростки — детское: модель на фото ростом 152 см, «Размер товара на модели» 152 (шкала роста).
3. **Заголовок — `<name>` без хвоста бренда** («… Глория Джинс»). `<model>` есть у 203 офферов,
   и это посадка («oversize», «свободный»), а не название; адаптер тогда кладёт `<name>` в
   `attrs["name"]`.
4. **Оффер = модель × цвет** (`id` = «BAC014240-1», `group_id` = модель) — он и ключ карточки.
5. **Размеров в фиде нет вовсе** (только «ПолнотаРазмеровМодели» вида «5/5») → `has_sizes =
   False`, на карточке «Размеры на сайте магазина».
6. **Кадры** `…_515Wx515H.jpg` — это 666×848. Тот же CDN отдаёт пресет `_1200Wx1200H`
   (1257×1600); незнакомый пресет отдаёт оригинал 2750×3500 на 2 МБ, поэтому пресет — ровно этот.
7. **Описание настоящее**, но с HTML-сущностями (`&mdash;`, `&nbsp;`) и дисклеймером «Цвет товара
   может незначительно отличаться…» — сущности раскрываем, дисклеймер снимаем.

Не берём (узлы `None` или стоп-слова): бельё, носки, колготки, пижамы и домашнее, пляжное — D-0.35
/ D-0.43; спортивные узлы (владелец 23.09), кроме свитшотов, толстовок и худи: у Gloria все
толстовки лежат в «Спортивной одежде», это повседневный верх (как узлы «Худи» / «Свитшоты» у
befree); перчатки, варежки, ремни, рюкзаки (владелец 29.09); кошельки (мерч с персонажами);
украшения, очки, для волос, телефонные, канцелярия, бутылки, брелоки, игрушки-антистресс,
галстуки, комплекты. Боди («Женские боди», топы в рубчик) сняты общим правилом D-0.35 — исключение
владелец делал только для Gate31.
"""

from __future__ import annotations

import html
import re
from typing import ClassVar

from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.admitad_love_republic import MAX_DESCRIPTION, clean_description
from app.shop.connectors.base import (
    MAX_PICTURES,
    CategoryResolution,
    StoreConnector,
    kids_resolution,
    normalize_text,
)
from app.shop.dto import Audience, Branch, NetworkKey, Placement, RawOffer

SUBPATH_SEP = " / "

# Сегмент дерева после «Каталог» → (ветка, пол детской вещи). Чего здесь нет — мимо (D-0.19).
_SEGMENTS: dict[tuple[str, ...], tuple[Branch, Audience | None]] = {
    ("женщины",): ("women", None),
    ("девушки и парни", "девушки"): ("women", None),
    ("подростки", "девочки-подростки"): ("kids", "GIRL"),
    ("подростки", "мальчики-подростки"): ("kids", "BOY"),
    ("дети", "девочки"): ("kids", "GIRL"),
    ("дети", "мальчики"): ("kids", "BOY"),
}
_CATALOG_ROOT = "каталог"

# Узлы, где слово названия сильнее узла и вне его группы (`title_first` точечно): толстовки,
# худи и свитшоты «Спортивной одежды» — на живом фиде 06.10 там 38 бомберов и курток на молнии
# (25 женских, 13 детских).
# Глобально флаг не включаем: «Утеплённый комбинезон» в верхней одежде стал бы платьем.
_TITLE_WINS: frozenset[str] = frozenset(
    {
        "спортивная одежда / свитшоты",
        "спортивная одежда / толстовки",
        "спортивная одежда / худи",
    }
)

# Пол в имени узла: «Женские брюки», «Брюки для девочек-подростков» → «брюки». Только начало и
# конец имени: «Другие женские аксессуары» остаются как есть (и стоят в словаре так).
_AUDIENCE_RE = re.compile(
    r"^(?:женские|женская|женское|женский)\s+|"
    r"\s+для\s+(?:девочек[\s-]подростков|мальчиков[\s-]подростков|девочек|мальчиков|девушек"
    r"|парней|женщин)$"
)

# Хвост бренда в `<name>`. Бренд в `<vendor>` латиницей («Gloria Jeans»), в названии — кириллицей.
_BRAND_TAILS: tuple[str, ...] = ("Глория Джинс",)

# §6 шапки: пресет превью → пресет 1257×1600.
_PRESET_RE = re.compile(r"_\d+Wx\d+H(\.jpe?g)$", re.IGNORECASE)
_FULL_PRESET = r"_1200Wx1200H\1"

# §7 шапки. Дисклеймер встречается и отдельным абзацем, и вклеенным между фразами без пробела
# («3 пары.Цвет товара … экрана.Практичное решение…») — на его месте остаётся перевод строки.
# Четыре редакции на живых фидах: «цвета» / «оттенка», с «вашего» и без, дефис обычный и
# неразрывный (U+2011).
_DISCLAIMER_RE = re.compile(
    r"Цвет товара может незначительно отличаться от реального (?:цвета|оттенка) "
    r"из[-‑]за особенностей (?:вашего )?экрана\.?"
)
_DESCRIPTION_SCAN_LIMIT = MAX_DESCRIPTION * 4


def type_name(segment: str) -> str:
    """Имя узла без пола: «Женские джинсы Клёш» → «джинсы клеш», «Шапки для девочек» → «шапки»."""
    text = normalize_text(segment)
    prev = None
    while prev != text:
        prev = text
        text = _AUDIENCE_RE.sub("", text).strip()
    return text


class AdmitadGloriaJeansConnector(StoreConnector):
    key: ClassVar[str] = "admitad_gloria_jeans"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "197406"
    display_name: ClassVar[str] = "Gloria Jeans"
    # Обе ленты: ветка каждой карточки — в `attrs.branch`, лента выбирается по ней.
    placement: ClassVar[Placement] = "both"
    has_sizes: ClassVar[bool] = False  # §5 шапки
    # Региональный фид Москвы и области (шапка модуля; вопрос владельцу — в доке).
    feed_names: ClassVar[tuple[str, ...] | None] = ("москва и МО",)

    # Ключ — подпуть без корня, сегмента и пола (§1 шапки); значение — ВЗРОСЛЫЙ атомик (уточняется
    # словом названия внутри его группы), ключ ГРУППЫ (атомик только из названия) или None =
    # знаем и не импортируем. Модификаторы («Широкие», «Клёш», «Оверсайз», «Утеплённые») в словаре
    # не перечислены: они наследуют родителя по префиксу. Бельё («бельё», «нижнее бельё»), боди
    # и купальники в словаре не нужны: их раньше снимают стоп-слова узла D-0.35.
    category_map: ClassVar[dict[str, str | None]] = {
        # ── Верх ────────────────────────────────────────────────────────────────────────────
        "футболки и лонгсливы": "TOPS_TSHIRTS",  # «топ» уточняет в TOPS_TOPS
        "футболки и лонгсливы / топы и майки": "TOPS_TOPS",
        "футболки и лонгсливы / футболки / топы": "TOPS_TOPS",
        "топы и майки": "TOPS_TOPS",  # «майка» уточняет в TOPS_TSHIRTS
        "рубашки и блузки": "TOPS_SHIRTS",
        "блузки и рубашки": "TOPS_SHIRTS",
        "рубашки": "TOPS_SHIRTS",
        "свитеры и джемперы": "TOPS_SWEATERS",  # джемперы-поло, водолазки, кардиганы наследуют
        "свитеры и джемперы / трикотажные жилеты": "OUTERWEAR_VESTS",
        "свитеры и джемперы / жилеты": "OUTERWEAR_VESTS",
        "худи и свитшоты": "TOPS_HOODIES",
        # Спорт не берём (владелец 23.09), но толстовки у Gloria живут только здесь (шапка).
        "спортивная одежда": None,
        "спортивная одежда / свитшоты": "TOPS_HOODIES",
        "спортивная одежда / толстовки": "TOPS_HOODIES",
        "спортивная одежда / худи": "TOPS_HOODIES",
        # ── Низ ─────────────────────────────────────────────────────────────────────────────
        "брюки": "BOTTOMS_PANTS",  # утеплённые, школьные, клёш наследуют
        "брюки / легинсы": "BOTTOMS_LEGGINGS",
        "джинсы": "BOTTOMS_JEANS",
        "джинсы / джинсовые комбинезоны": "DRESSES_JUMPSUITS",
        "легинсы": "BOTTOMS_LEGGINGS",
        "шорты": "BOTTOMS_SHORTS",
        "шорты / комбинезоны": "DRESSES_JUMPSUITS",
        "шорты / велосипедки": "BOTTOMS_LEGGINGS",
        "шорты / плавательные шорты": None,
        "шорты / пляжные шорты": None,
        "юбки": "BOTTOMS_SKIRTS",
        "юбки / спортивные юбки": None,
        # ── Платья ──────────────────────────────────────────────────────────────────────────
        "платья и сарафаны": "DRESSES_DRESSES",  # «сарафан» уточняет
        "платья и сарафаны / комбинезоны": "DRESSES_JUMPSUITS",
        "платья и сарафаны / платья / комбинезоны": "DRESSES_JUMPSUITS",
        "комбинезоны": "DRESSES_JUMPSUITS",
        # ── Жакеты и жилеты ─────────────────────────────────────────────────────────────────
        "пиджаки и жилеты": "OUTERWEAR_BLAZERS",
        "пиджаки и жилеты / жилеты": "OUTERWEAR_VESTS",
        "пиджаки и жилеты / костюмные жилеты": "OUTERWEAR_VESTS",
        "жакеты": "OUTERWEAR_BLAZERS",
        # ── Верхняя одежда ──────────────────────────────────────────────────────────────────
        # Атомик, а не группа: «Утеплённый комбинезон» (слово группы DRESSES) остаётся курткой,
        # как зимние комбинезоны у SELA и Спортмастера; «пуховик», «парка», «пальто» уточняют.
        "верхняя одежда": "OUTERWEAR_JACKETS",
        "верхняя одежда / пальто": "OUTERWEAR_COATS",
        "верхняя одежда / пуховики": "OUTERWEAR_PUFFERS",
        "верхняя одежда / куртки / парки": "OUTERWEAR_PUFFERS",
        "верхняя одежда / утепленные жилеты": "OUTERWEAR_VESTS",
        "верхняя одежда / ветровки": "OUTERWEAR_RAINCOATS",
        "верхняя одежда / куртки / ветровки": "OUTERWEAR_RAINCOATS",
        "верхняя одежда / тренчи": "OUTERWEAR_RAINCOATS",
        "верхняя одежда / тренчи для девочки-подростков": "OUTERWEAR_RAINCOATS",
        # ── Обувь ───────────────────────────────────────────────────────────────────────────
        "обувь": "FOOTWEAR",  # голый узел: слово решает
        "обувь / балетки": "FOOTWEAR_SHOES",
        "обувь / туфли": "FOOTWEAR_SHOES",
        "обувь / лоферы": "FOOTWEAR_SHOES",
        "обувь / мокасины": "FOOTWEAR_SHOES",
        "обувь / кеды": "FOOTWEAR_SNEAKERS",
        "обувь / кроссовки": "FOOTWEAR_SNEAKERS",
        "обувь / ботинки": "FOOTWEAR_BOOTS",
        "обувь / ботинки и сапоги": "FOOTWEAR_BOOTS",
        "обувь / босоножки": "FOOTWEAR_SANDALS",
        "обувь / сандалии": "FOOTWEAR_SANDALS",
        "обувь / шлепанцы": None,  # владелец 06.10
        "обувь / тапочки": None,  # домашнее
        # ── Школьная форма (детям — да, если не спорт) ──────────────────────────────────────
        # Голый узел и «… форма» в словаре нет намеренно: тип только из слова названия.
        "школьная одежда / школьные платья": "DRESSES_DRESSES",
        "школьная одежда / школьные юбки": "BOTTOMS_SKIRTS",
        "школьная одежда / школьные шорты": "BOTTOMS_SHORTS",
        "школьная одежда / жилеты": "OUTERWEAR_VESTS",
        "школьная одежда / пиджаки": "OUTERWEAR_BLAZERS",
        "школьная одежда / школьные жакеты и жилеты": "OUTERWEAR_BLAZERS",
        "школьная одежда / школьные свитеры и джемперы": "TOPS_SWEATERS",
        # ── Аксессуары ──────────────────────────────────────────────────────────────────────
        "аксессуары": "ACCESSORIES",  # голый узел: слово решает, иначе очередь модератора
        "аксессуары / шапки": "ACC_HATS",
        "аксессуары / головные уборы": "ACC_HATS",
        "аксессуары / бейсболки": None,  # владелец 06.10
        "аксессуары / головные уборы / косынки": None,  # владелец 06.10
        "аксессуары / головные уборы / банданы": None,  # владелец 06.10
        "аксессуары / косынки": None,  # владелец 06.10
        "аксессуары / шарфы": None,  # владелец 06.10
        "аксессуары / шарфы и платки": None,  # владелец 06.10
        "аксессуары / платки": "ACC_SCARVES",
        "аксессуары / сумки": "BAGS_BAGS",
        "аксессуары / сумки и рюкзаки": None,  # владелец 06.10
        "аксессуары / сумки, рюкзаки и кошельки": None,  # владелец 06.10
        # Владелец 29.09: перчатки, варежки, ремни, рюкзаки не берём.
        "аксессуары / перчатки": None,
        "аксессуары / варежки": None,
        "аксессуары / перчатки и варежки": None,
        "аксессуары / ремни": None,
        "аксессуары / сумки и рюкзаки / рюкзаки": None,
        "аксессуары / сумки, рюкзаки и кошельки / рюкзаки": None,
        # Кошельки с персонажами и брелоки-кошельки — мерч, не аксессуар одежды (вопрос в доке).
        "аксессуары / сумки и рюкзаки / кошельки": None,
        "аксессуары / сумки, рюкзаки и кошельки / кошельки": None,
        "аксессуары / сумки и рюкзаки / косметички": None,
        # D-0.43 и не наш ассортимент.
        "аксессуары / украшения": None,
        "аксессуары / солнцезащитные очки": None,
        "аксессуары / аксессуары для волос": None,
        "аксессуары / аксессуары для мобильных телефонов": None,
        "аксессуары / аксессуары для праздника": None,
        "аксессуары / бутылки для воды": None,
        "аксессуары / канцелярия": None,
        "аксессуары / красота": None,
        "аксессуары / галстуки": None,
        "аксессуары / другие аксессуары": None,
        "аксессуары / другие аксекссуары": None,  # опечатка магазина
        "аксессуары / другие женские аксессуары": None,
        # ── Домашнее, бельё, пляж, наборы ───────────────────────────────────────────────────
        "пижамы": None,
        "пижамы и сорочки": None,
        "домашняя одежда": None,
        "одежда для дома и белье": None,
        "носки": None,
        "носки и колготки": None,
        "колготки": None,
        "пляжная одежда": None,
        "пляжная одежда и аксессуары": None,
        "комплекты одежды": None,
    }

    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {
        "ACC_SCARVES": ("косынка", "косынки"),
        "ACC_HATS": ("капор", "балаклава", "балаклавы"),
        "BOTTOMS_SHORTS": ("бермуды",),
        "BOTTOMS_LEGGINGS": ("велосипедки",),
        "TOPS_HOODIES": ("олимпийка", "олимпийки"),
    }
    # Носочные формы, которых нет в общих стоп-словах; галстуки, брелоки, игрушки-антистресс —
    # не наш ассортимент («игрушка» в лексиконе модерации — KIDS_TOYS).
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset(
        {
            "гольфы",
            "получулки",
            "подследники",
            "следки",
            "галстук",
            "галстуки",
            "брелок",
            "брелоки",
            "игрушка",
            "антистресс",
        }
    )

    # ── ветка и пол ─────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _split(raw: RawOffer) -> tuple[tuple[str, ...] | None, tuple[str, ...]]:
        """(сегмент, подпуть после него); сегмент не из `_SEGMENTS` — (None, ())."""
        path = raw.category_path
        if path and normalize_text(path[0]) == _CATALOG_ROOT:
            path = path[1:]
        if not path:
            return None, ()
        one = (normalize_text(path[0]),)
        if one in _SEGMENTS:
            return one, path[1:]
        two = tuple(normalize_text(p) for p in path[:2])
        if len(two) == 2 and two in _SEGMENTS:
            return two, path[2:]
        return None, ()

    def branch_of(self, raw: RawOffer) -> Branch | None:
        segment, _ = self._split(raw)
        return _SEGMENTS[segment][0] if segment is not None else None

    def audience_of(self, raw: RawOffer) -> Audience | None:
        segment, _ = self._split(raw)
        return _SEGMENTS[segment][1] if segment is not None else None

    # ── узел = подпуть без пола ──────────────────────────────────────────────────────────────
    def node_key(self, raw: RawOffer) -> str | None:
        """«брюки / широкие брюки»; оффер прямо в сегменте («Дети / Девочки») — None."""
        _, rest = self._split(raw)
        return SUBPATH_SEP.join(type_name(p) for p in rest) or None

    def lookup(self, node_key: str) -> tuple[str, str | None] | None:
        """Самый длинный префикс ключа, известный словарю, и его значение; None — ни одного."""
        parts = node_key.split(SUBPATH_SEP)
        for n in range(len(parts), 0, -1):
            prefix = SUBPATH_SEP.join(parts[:n])
            if prefix in self._category_map:
                return prefix, self._category_map[prefix]
        return None

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Узел (по префиксу) решает, слово названия уточняет внутри группы узла. Узел, которого
        нет в словаре ни одним префиксом (новая ветка дерева, голая «Школьная одежда»), — атомик
        по слову названия; нет и слова — очередь модератора."""
        node = self.node_key(raw)
        found = self.lookup(node) if node is not None else None
        title = self.match_title(raw)
        word = self.atomic_from_title(title)
        if found is not None and found[1] is not None and word and found[0] in _TITLE_WINS:
            # Толстовки «Спортивной одежды» — это и бомберы, и куртки из скубы на молнии.
            node_atomic = found[1] if found[1] in ATOMIC_TO_GROUP else None
            adult = CategoryResolution(word, ATOMIC_TO_GROUP[word], node_atomic, False)
        elif found is not None:
            adult = self.resolution_for(found[1], title)
        else:
            adult = (
                CategoryResolution(word, ATOMIC_TO_GROUP[word], None, False)
                if word is not None
                else CategoryResolution(None, None, None, False)
            )
        return kids_resolution(adult) if self.branch_of(raw) == "kids" else adult

    # ── ключ карточки: оффер = модель × цвет ────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        return raw.id

    # ── что показываем ──────────────────────────────────────────────────────────────────────
    def match_title(self, raw: RawOffer) -> str:
        return strip_brand(raw.attrs.get("name") or raw.title, raw.vendor)

    def display_title(self, raw: RawOffer) -> str:
        return self.match_title(raw)

    def description_of(self, raw: RawOffer) -> str | None:
        return clean_gloria_description(raw.description)

    def materials_of(self, raw: RawOffer) -> list[str]:
        """Состав — `param[Состав]` («55% хлопок, 45% полиэстер», у 93 % офферов); «Материал» у
        магазина — одно главное волокно и есть у пятой части."""
        return [v.strip() for v in raw.params.get("Состав", [])[:1] if v.strip()]

    def gallery(self, group: list[RawOffer]) -> list[str]:
        """Кадры пресета 1257×1600 вместо 666×848 (§6 шапки), без повторов, не больше
        `MAX_PICTURES`."""
        out: list[str] = []
        for offer in group:
            for url in offer.pictures:
                full = full_size_picture(url)
                if full not in out:
                    out.append(full)
                    if len(out) >= MAX_PICTURES:
                        return out
        return out


def strip_brand(name: str, vendor: str | None) -> str:
    """«Синие джинсы клёш Глория Джинс» → «Синие джинсы клёш». Снимается хвост, равный бренду
    магазина кириллицей или `<vendor>` (без учёта регистра); пустой остаток — название как было."""
    text = " ".join(name.split())
    tails = [*_BRAND_TAILS, *([" ".join(vendor.split())] if vendor else [])]
    low = text.lower()
    for tail in tails:
        if tail and low.endswith(" " + tail.lower()):
            rest = text[: -len(tail) - 1].rstrip()
            if rest:
                return rest[0].upper() + rest[1:]
    return text


def full_size_picture(url: str) -> str:
    """`…_BAC014240-1_01_515Wx515H.jpg` → `…_01_1200Wx1200H.jpg`; адрес без пресета не трогается."""
    return _PRESET_RE.sub(_FULL_PRESET, url, count=1)


def clean_gloria_description(text: str | None) -> str | None:
    """HTML-сущности раскрыты (`&mdash;` → «—», `&nbsp;` → пробел), дисклеймер про цвет экрана
    снят, дальше как у Love Republic."""
    if not text:
        return None
    text = html.unescape(text[:_DESCRIPTION_SCAN_LIMIT]).replace("\xa0", " ")
    return clean_description(_DISCLAIMER_RE.sub("\n", text))
