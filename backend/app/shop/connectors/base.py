"""`StoreConnector`: общие правила нормализации карточки магазина (19-feed-mapping.md §3, §4, §6).

Порядок проверок у карточки фиксированный, и он важен:
1. ветка (`branch_of`): только «Женщинам» и «Детям», мужское и всё вне этих корней
   отбрасывается ДО маппинга (D-0.19);
2. исключения (`is_excluded`): узлы и слова белья, носков, термобелья, купальников (D-0.35);
   колготки владелец явно оставил;
3. словарь узлов коннектора (`category_map`): узел → атомик или группа; `None` = узел осознанно
   не импортируем (`ignored`); узла в словаре нет → карточка `unmapped`, в очередь модератора;
4. уточнение атомика по слову в названии (`refine_atomic`): тем же механизмом, что лексикон
   модерации `ATOMIC_LABEL_LEXICON`, плюс словарь слов фидов ниже.

Размеры: таблица у каждого коннектора своя (D-0.36), нераспознанная метка остаётся
`size_label` без `size`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from typing import ClassVar, NamedTuple

from app.models.enums import ItemSize, SizeScale
from app.services.category_service import (
    ATOMIC_LABEL_LEXICON,
    ATOMIC_TO_GROUP,
    CATEGORY_GROUP_KEYS,
    CATEGORY_SEED,
)
from app.shop.dto import (
    Audience,
    Branch,
    NetworkKey,
    NormalizedProduct,
    NormalizedSku,
    Placement,
    ProductAttrs,
    RawOffer,
)

_WORD_RE = re.compile(r"[a-zа-я0-9]+")
_SPACES_RE = re.compile(r"\s+")

# Потолок числа фото на карточку (security 21.09, L-2): `<picture>` пишет магазин, и каждая
# ссылка — отдельное скачивание до 8 МБ в медиа-воркере. Галерее карточки больше и не нужно.
MAX_PICTURES = 8


class CategoryResolution(NamedTuple):
    """Что коннектор знает о категории карточки.

    `category_key` — атомик карточки (из узла, из слова названия или из того и другого);
    `group_key` — группа для подсказки модератору;
    `node_category_key` — атомик, который даёт САМ узел (None = узел даёт только группу, и
    атомик, если он есть, пришёл из слова названия — 19-feed-mapping §3.4);
    `ignored` — узел помечен в словаре как «не импортируем» (D-0.35).
    """

    category_key: str | None
    group_key: str | None
    node_category_key: str | None
    ignored: bool


#: Сегмент детской ветки фида → пол вещи (план ленты 25.09, Ф3). «Малыши» пола не говорят.
SEGMENT_AUDIENCE: dict[str, Audience] = {"девочки": "GIRL", "мальчики": "BOY"}


def normalize_text(text: str) -> str:
    """Нижний регистр, ё→е, схлопнутые пробелы — единая форма для ключей словарей и токенов."""
    return _SPACES_RE.sub(" ", text.strip().lower().replace("ё", "е"))


def tokens(text: str) -> list[str]:
    """Слова названия/узла в порядке появления: дефисы и запятые режут («Джемпер-поло» →
    джемпер, поло; «Носки и колготки» → носки, и, колготки). Первое слово в русских названиях
    товаров — существительное-голова, поэтому порядок значим: первое совпадение побеждает."""
    return _WORD_RE.findall(normalize_text(text))


def normalize_size_label(label: str) -> str:
    return _SPACES_RE.sub(" ", label.strip().upper())


# Шкала размера атомика — из живого каталога (D-52): у шапок, сумок, колготок оси размера НЕТ,
# и «56» у шапки — обхват головы, а не APPAREL_56. Метка таких карточек остаётся текстом.
ATOMIC_SIZE_SCALE: dict[str, SizeScale | None] = {
    str(row["key"]): (row["size_scale"] if isinstance(row["size_scale"], SizeScale) else None)
    for row in CATEGORY_SEED
}
# Группа без атомика (карточка `unmapped`): шкала по группе, чтобы SKU не терять; после того как
# модератор смапит узел, следующее снятие пересчитает размеры уже по атомику.
_GROUP_FALLBACK_SCALE: dict[str, SizeScale] = {
    "FOOTWEAR": SizeScale.SHOE,
    "KIDS": SizeScale.KIDS_HEIGHT,
}


# ── D-0.35: что не импортируем ни от одного магазина ────────────────────────────────────────
# Точное совпадение токена, НЕ префикс: «бра» не должно ловить «браслет».
EXCLUDED_TITLE_TOKENS: frozenset[str] = frozenset(
    {
        "бюстгальтер",
        "бюстгальтеры",
        "бра",
        "бралетт",
        "бралет",
        "лиф",
        "трусы",
        "трусики",
        "стринги",
        "слипы",
        "боди",
        "корсет",
        "корсеты",
        "купальник",
        "купальники",
        "плавки",
        "бикини",
        "носки",
        "носок",
        "термобелье",  # «ё» схлопывается в normalize_text, отдельная форма не нужна
    }
)
# Наши атомики, которых в магазинных лентах не будет ни от какого магазина (D-0.43, владелец
# 21.09: «мы не работаем с бижутерией и очками, только аксессуары одежды типа ремней, сумок и
# перчаток; носки и колготки тоже минус»). Проверяется по ИТОГОВОМУ атомику карточки, а не по
# узлу фида: у Zarina категория берётся из слова названия, и «Серьги-кольца» узлом не опознаются.
#
# Это правило МАГАЗИННЫХ лент, не таксономии: в Даром колготки и украшения остаются (D-56, D-71
# трогать не надо), человек по-прежнему может отдать бабушкины серьги.
EXCLUDED_ATOMICS: frozenset[str] = frozenset({"ACC_JEWELRY", "ACC_GLASSES", "UNDER_TIGHTS"})

# Взрослый атомик → детский. Детских атомиков всего семь и они намеренно крупные (D-83 §2),
# поэтому перевод идёт по ГРУППЕ взрослого атомика, а исключения — поимённо. Живёт здесь, а не в
# коннекторе: правило общее для всех магазинов с детской веткой (первым был Ostin, вторым —
# Спортмастер), и вторая копия таблицы разъехалась бы с первой молча.
_KIDS_BY_GROUP: dict[str, str] = {
    "TOPS": "KIDS_TOPS",
    "BOTTOMS": "KIDS_BOTTOMS",
    "DRESSES": "KIDS_DRESSES",
    "OUTERWEAR": "KIDS_OUTERWEAR",
    "FOOTWEAR": "KIDS_FOOTWEAR",
    "BAGS": "KIDS_ACCESSORIES",
    "ACCESSORIES": "KIDS_ACCESSORIES",
    # Пижамы и колготки: «Детская одежда (другое)» — честное «остальное», а не ложный верх.
    "UNDERWEAR_HOME": "KIDS_CLOTHING",
    "SWIMWEAR": "KIDS_CLOTHING",  # недостижимо: купальники исключены раньше (D-0.35)
}
_KIDS_BY_ATOMIC: dict[str, str] = {
    "BOTTOMS_SKIRTS": "KIDS_DRESSES",  # атомик так и называется: «Детские платья и юбки»
}


def kids_atomic(adult: str | None) -> str | None:
    """Детский атомик по взрослому. None → None (нечего переводить)."""
    if adult is None:
        return None
    mapped = _KIDS_BY_ATOMIC.get(adult)
    if mapped is not None:
        return mapped
    return _KIDS_BY_GROUP.get(ATOMIC_TO_GROUP.get(adult, ""))


def kids_resolution(adult: CategoryResolution) -> CategoryResolution:
    """Итог по детской ветке из взрослого разрешения того же словаря (D-0.40): атомик и атомик
    узла переводятся `kids_atomic`, группа-подсказка для очереди модератора всегда одна — KIDS.

    `ignored` проходит как есть. D-0.43 проверяется по ВЗРОСЛОМУ атомику и тоже проходит как
    есть: детские серьги, очки и колготки после перевода стали бы `KIDS_ACCESSORIES` /
    `KIDS_CLOTHING` и проскочили бы правило; карточка всё равно не импортируется, переводить её
    незачем. Третий магазин с детской веткой (SELA после Ostin и Спортмастера) — правило общее,
    третья копия разъехалась бы с первыми двумя молча.
    """
    if adult.ignored or adult.category_key in EXCLUDED_ATOMICS:
        return adult
    atomic = kids_atomic(adult.category_key)
    node_atomic = kids_atomic(adult.node_category_key)
    group = "KIDS" if (atomic or node_atomic or adult.group_key) else None
    return CategoryResolution(atomic, group, node_atomic, False)


# Узлы дерева фида: любое имя узла на пути от корня к листу с таким токеном исключает карточку.
# «носки» здесь НЕТ намеренно: у Finn Flare узел «Носки и колготки» общий, колготки нужны, носки
# отсекает словарь слов по названию.
EXCLUDED_NODE_TOKENS: frozenset[str] = frozenset(
    {
        "белье",
        "термобелье",
        "бюстгальтеры",
        "трусы",
        "боди",
        "корсеты",
        "купальники",
        "плавки",
        "бикини",
    }
)

# ── Слова названий → атомик ───────────────────────────────────────────────────────────────
# Лексикон модерации (`ATOMIC_LABEL_LEXICON`) намеренно узкий: там только слова, однозначные для
# ФОТО. Для текста фида однозначны куда больше слов («брюки» в названии товара — брюки, не
# джинсы), поэтому слой Shop держит свой словарь и сливает его с модерационным. Формы —
# именительный падеж, ед. и мн. число: названия в фидах именно такие. Слова, значимые и для
# верха, и для белья («сорочка»), не включаем.
SHOP_TITLE_LEXICON: dict[str, tuple[str, ...]] = {
    "TOPS_TSHIRTS": ("футболка", "футболки", "майка", "майки", "лонгслив", "лонгсливы", "поло"),
    "TOPS_SHIRTS": ("рубашка", "рубашки", "блузка", "блузки", "блуза", "блузы"),
    "TOPS_SWEATERS": (
        "свитер",
        "свитеры",
        "свитера",
        "джемпер",
        "джемперы",
        "джемпера",
        "кардиган",
        "кардиганы",
        "пуловер",
        "пуловеры",
        "водолазка",
        "водолазки",
        "кофта",
        "кофты",
    ),
    "TOPS_HOODIES": ("худи", "свитшот", "свитшоты", "толстовка", "толстовки"),
    "TOPS_TOPS": ("топ", "топы"),
    "BOTTOMS_JEANS": ("джинсы",),
    "BOTTOMS_PANTS": ("брюки", "джоггеры", "штаны", "чиносы", "слаксы", "кюлоты"),
    "BOTTOMS_SKIRTS": ("юбка", "юбки"),
    "BOTTOMS_SHORTS": ("шорты",),
    "BOTTOMS_LEGGINGS": ("легинсы", "леггинсы", "лосины"),
    "DRESSES_DRESSES": ("платье", "платья"),
    "DRESSES_JUMPSUITS": ("комбинезон", "комбинезоны", "полукомбинезон"),
    "DRESSES_SUNDRESSES": ("сарафан", "сарафаны"),
    "OUTERWEAR_JACKETS": ("куртка", "куртки", "бомбер", "бомберы", "косуха", "анорак"),
    "OUTERWEAR_COATS": ("пальто", "полупальто", "шуба", "шубы", "дубленка", "дубленки"),
    "OUTERWEAR_PUFFERS": ("пуховик", "пуховики", "парка", "парки"),
    "OUTERWEAR_RAINCOATS": (
        "плащ",
        "плащи",
        "ветровка",
        "ветровки",
        "тренч",
        "тренчкот",
        "дождевик",
    ),
    "OUTERWEAR_VESTS": ("жилет", "жилетка", "жилеты"),
    "FOOTWEAR_SNEAKERS": ("кроссовки", "кеды", "сникерсы", "слипоны"),
    "FOOTWEAR_BOOTS": (
        "ботинки",
        "сапоги",
        "полусапоги",
        "ботильоны",
        "челси",
        "угги",
        "ботфорты",
    ),
    "FOOTWEAR_SHOES": ("туфли", "лоферы", "лодочки", "мокасины", "балетки", "оксфорды", "броги"),
    # «шлёпанцы» и «вьетнамки» — пляжная пара, а не домашняя: тапочки и сланцы живут в
    # FOOTWEAR_HOME лексикона модерации, и пересекаться формам нельзя (`build_token_index` упадёт).
    "FOOTWEAR_SANDALS": (
        "босоножки",
        "сандалии",
        "сабо",
        "мюли",
        "пантолеты",
        "шлепанцы",
        "вьетнамки",
        "шлепки",
    ),
    "BAGS_BAGS": ("сумка", "сумки", "шоппер", "шопер", "тоут"),
    "BAGS_BACKPACKS": ("рюкзак", "рюкзаки"),
    "BAGS_CLUTCHES": ("клатч", "клатчи", "кошелек", "кошельки", "картхолдер", "портмоне"),
    "ACC_HATS": (
        "шапка",
        "шапки",
        "бини",
        "кепка",
        "кепки",
        "бейсболка",
        "бейсболки",
        "панама",
        "панамы",
        "шляпа",
        "шляпы",
        "берет",
        "ушанка",
    ),
    "ACC_SCARVES": ("шарф", "шарфы", "платок", "платки", "снуд", "палантин", "бандана"),
    "ACC_GLOVES": ("перчатки", "варежки", "митенки"),
    "ACC_BELTS": ("ремень", "ремни", "пояс"),
    "ACC_GLASSES": ("очки",),
    "ACC_JEWELRY": (
        "серьги",
        "кольцо",
        "кольца",
        "браслет",
        "браслеты",
        "колье",
        "подвеска",
        "цепочка",
        "брошь",
        "украшение",
    ),
    "UNDER_SLEEPWEAR": ("пижама", "пижамы", "халат", "халаты"),
    "UNDER_TIGHTS": ("колготки", "колготы"),
    "SWIM_BEACHWEAR": ("парео",),
}


def build_token_index(*lexicons: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """Слить лексиконы в индекс «форма → атомик». Одна форма на два атомика — ошибка
    программиста, падаем при импорте, а не молча берём последний."""
    index: dict[str, str] = {}
    for lexicon in lexicons:
        for atomic, forms in lexicon.items():
            if atomic not in ATOMIC_TO_GROUP:
                raise ValueError(f"shop lexicon: unknown atomic {atomic!r}")
            for form in forms:
                form_n = normalize_text(form)
                prev = index.get(form_n)
                if prev is not None and prev != atomic:
                    raise ValueError(f"shop lexicon: {form!r} maps to both {prev} and {atomic}")
                index[form_n] = atomic
    return index


class StoreConnector:
    """Один магазин в одной сети. Подкласс задаёт константы; логика общая.

    `category_map`: ключ — узел фида (по умолчанию лист дерева по имени, `node_key`), значение —
    наш атомик (уточняется словом в названии внутри его группы), или
    ключ ГРУППЫ (атомик целиком из названия; не нашли — `unmapped` с подсказкой группы), или
    `None` (узел осознанно не импортируем). Узла в словаре нет — `unmapped`.
    """

    key: ClassVar[str]
    network: ClassVar[NetworkKey]
    external_id: ClassVar[str]
    display_name: ClassVar[str]
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True
    # Какие фиды программы читать (Gloria Jeans, 06.10: у программы восемь региональных фидов в
    # `feeds_info`, у POIZON — десять кусков одного каталога). None — `products_xml_link`, как у
    # всех магазинов до Gloria Jeans (это первый фид списка); кортеж имён — фиды с такими именами
    # (сравнение без регистра, ё = е, пробелы схлопнуты), названного фида нет — снятие падает
    # `NetworkError`, а не молча читает другой регион; `ALL_FEEDS` — все фиды программы по порядку.
    # Офферы с одним id из разных фидов склеивает `sync.build_products` (первый побеждает).
    feed_names: ClassVar[tuple[str, ...] | None] = None
    # корень дерева фида → ветка; всё остальное (Мужчинам, СПОРТ, ПУТЕШЕСТВИЯ) отбрасывается
    branch_roots: ClassVar[dict[str, Branch]] = {"женщинам": "women", "детям": "kids"}
    category_map: ClassVar[dict[str, str | None]] = {}
    # Узлы, чьи ИМЕНА не проверяются стоп-словами D-0.35 (слова названия проверяются всегда).
    # Нужны там, где магазин сложил в один узел запрещённое и обычное: у Love Republic узел
    # «Корсеты | Топы» это 192 топа и 7 корсетов, и вычёркивать по слову «корсеты» в имени узла
    # значит потерять топы. Сами корсеты снимет стоп-слово в названии.
    allowed_node_names: ClassVar[frozenset[str]] = frozenset()
    # Стоп-слова D-0.35, которые магазину разрешены в НАЗВАНИИ: у Gate31 «корсет» — жилет из
    # костюмной ткани, «боди» — топ (владелец 28.09). Правило для прочих магазинов не меняется.
    allowed_title_tokens: ClassVar[frozenset[str]] = frozenset()
    size_map: ClassVar[dict[str, ItemSize]] = {}  # одежда: XS…3XL, 40…56 → APPAREL_*
    shoe_size_map: ClassVar[dict[str, ItemSize]] = {}  # обувь: 36…46 → SHOE_*
    kids_height_map: ClassVar[dict[str, ItemSize]] = {}  # детское: рост → KIDS_H_*
    kids_shoe_map: ClassVar[dict[str, ItemSize]] = {}  # детская обувь → KIDS_S_*
    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {}
    # Слово названия сильнее узла (Zarina, Gate31, befree): узлы магазина широкие или вовсе не про
    # тип вещи, а названия чистые — тип первым словом. Узел «не импортируем» всё равно сильнее
    # слова. Без флага — базовый порядок: атомик узла, слово уточняет только внутри его группы.
    title_first: ClassVar[bool] = False
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset()
    extra_excluded_node_tokens: ClassVar[frozenset[str]] = frozenset()

    def __init__(self) -> None:
        self._category_map: dict[str, str | None] = {}
        for node, target in self.category_map.items():
            if (
                target is not None
                and target not in ATOMIC_TO_GROUP
                and target not in CATEGORY_GROUP_KEYS
            ):
                raise ValueError(
                    f"{self.key}: category_map[{node!r}] = {target!r} is neither atomic nor group"
                )
            self._category_map[normalize_text(node)] = target
        self._token_index = build_token_index(
            ATOMIC_LABEL_LEXICON, SHOP_TITLE_LEXICON, self.extra_lexicon
        )
        self._excluded_title = (
            EXCLUDED_TITLE_TOKENS | {normalize_text(t) for t in self.extra_excluded_title_tokens}
        ) - {normalize_text(t) for t in self.allowed_title_tokens}
        self._excluded_node = EXCLUDED_NODE_TOKENS | {
            normalize_text(t) for t in self.extra_excluded_node_tokens
        }
        self._allowed_nodes = {normalize_text(n) for n in self.allowed_node_names}
        self._size_tables: dict[SizeScale, dict[str, ItemSize]] = {
            SizeScale.APPAREL: {normalize_size_label(k): v for k, v in self.size_map.items()},
            SizeScale.SHOE: {normalize_size_label(k): v for k, v in self.shoe_size_map.items()},
            SizeScale.KIDS_HEIGHT: {
                normalize_size_label(k): v for k, v in self.kids_height_map.items()
            },
            SizeScale.KIDS_SHOE: {
                normalize_size_label(k): v for k, v in self.kids_shoe_map.items()
            },
        }

    # ── 1. ветка ─────────────────────────────────────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        """None = отбросить (D-0.19). По корню дерева, НЕ по `param[Пол]`: унисекс-носки и шапки
        лежат в женской ветке и нужны (10-feed-first-store.md §2.4)."""
        if not raw.category_path:
            return None
        return self.branch_roots.get(normalize_text(raw.category_path[0]))

    def audience_of(self, raw: RawOffer) -> Audience | None:
        """Пол детской вещи по сегменту фида (план ленты 25.09, Ф3). Дефолт — не знаем; магазины,
        у которых детская ветка делится на девочек и мальчиков, переопределяют. Зовётся только
        для детской ветки."""
        return None

    # ── 2. исключения D-0.35 ─────────────────────────────────────────────────────────────────
    def match_title(self, raw: RawOffer) -> str:
        """Название, по которому работают стоп-слова D-0.35 и уточнение атомика словом. По
        умолчанию заголовок фида; SELA переопределяет: у неё `title` — артикул («SL6806011536»),
        а слова живут в `<name>` (`attrs["name"]`). Отдельно от `display_title`, потому что это
        разные оси: Ostin показывает название без хвоста «, Цвет», а матчит полное."""
        return raw.title

    def is_excluded(self, raw: RawOffer) -> str | None:
        """Причина исключения или None. Сначала узлы пути (`excluded_node:<узел>`), потом слова
        названия (`excluded_word:<слово>`)."""
        for node in raw.category_path:
            if normalize_text(node) in self._allowed_nodes:
                continue
            for tok in tokens(node):
                if tok in self._excluded_node:
                    return f"excluded_node:{node}"
        for tok in tokens(self.match_title(raw)):
            if tok in self._excluded_title:
                return f"excluded_word:{tok}"
        return None

    # ── 3. узел → категория ──────────────────────────────────────────────────────────────────
    def node_key(self, raw: RawOffer) -> str | None:
        """Ключ узла для `category_map`: имя листа дерева (нормализованное) или сетевой id."""
        if raw.category_path:
            return normalize_text(raw.category_path[-1])
        return raw.category_id

    def node_id(self, raw: RawOffer) -> str | None:
        """Ключ узла в карте категорий CRM (`shop_category_map.external_category_id`) — по нему
        модератор принимает решение на весь узел. Дефолт — категория фида; коннектор, который
        считает узлом не ветку дерева, а что-то своё (Ostin — товарную группу), переопределяет,
        иначе решение по узлу применялось бы не к тем карточкам."""
        return raw.category_id

    def node_label(self, raw: RawOffer) -> str | None:
        """Человеческий путь узла для очереди модератора и `external_category_path`."""
        if raw.category_path:
            return " / ".join(raw.category_path)
        return raw.category_id

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Категория карточки со следом происхождения (см. `CategoryResolution`)."""
        node = self.node_key(raw)
        known = node is not None and node in self._category_map
        target = self._category_map[node] if known and node is not None else None
        title = self.match_title(raw)
        if not self.title_first:
            if not known:
                return CategoryResolution(None, None, None, False)
            return self.resolution_for(target, title)
        # `title_first`: узел «не импортируем» → слово по всему лексикону → атомик узла (или
        # подсказка группы) → очередь модератора, если узла в словаре нет. `node_category_key` —
        # только атомик самого узла: по нему карта CRM заводит AUTO-строку, и решение модератора
        # по узлу не переклеивает карточки, чей атомик пришёл из слова (QA 21.09, дефект 2).
        if known and target is None:
            return CategoryResolution(None, None, None, True)
        atomic = self.atomic_from_title(title)
        if atomic is None:
            if target is None:
                return CategoryResolution(None, None, None, False)
            return self.resolution_for(target, title)
        node_atomic = target if target in ATOMIC_TO_GROUP else None
        return CategoryResolution(atomic, ATOMIC_TO_GROUP[atomic], node_atomic, False)

    def resolution_for(self, target: str | None, title: str) -> CategoryResolution:
        """Значение словаря (атомик, ключ группы или `None`) + название → итог по карточке.
        Вынесено из `resolve_category`, потому что у коннектора может быть НЕ один словарь: у
        Ostin женская и детская ветки мапятся в разные атомики одной и той же товарной группой."""
        if target is None:
            return CategoryResolution(None, None, None, True)
        # Узел даёт атомик только когда в словаре стоит атомик, а не ключ группы.
        node_atomic = target if target in ATOMIC_TO_GROUP else None
        atomic = self.refine_atomic(target, title)
        if atomic is not None:
            return CategoryResolution(atomic, ATOMIC_TO_GROUP[atomic], node_atomic, False)
        group = target if target in CATEGORY_GROUP_KEYS else ATOMIC_TO_GROUP[target]
        return CategoryResolution(None, group, node_atomic, False)

    # ── 4. уточнение по названию ─────────────────────────────────────────────────────────────
    def refine_atomic(self, group_or_atomic: str, title: str) -> str | None:
        """Атомик по слову названия ВНУТРИ группы узла. Узел дал атомик — он же и дефолт
        («Платья и сарафаны» → DRESSES_DRESSES, слово «сарафан» → DRESSES_SUNDRESSES); узел дал
        только группу — без слова возвращаем None (unmapped)."""
        if group_or_atomic in ATOMIC_TO_GROUP:
            group = ATOMIC_TO_GROUP[group_or_atomic]
            default: str | None = group_or_atomic
        elif group_or_atomic in CATEGORY_GROUP_KEYS:
            group = group_or_atomic
            default = None
        else:
            raise ValueError(f"{self.key}: {group_or_atomic!r} is neither atomic nor group")
        return self.atomic_from_title(title, group) or default

    def atomic_from_title(self, title: str, group: str | None = None) -> str | None:
        """Первое слово названия, известное лексикону (в пределах группы, если задана)."""
        for tok in tokens(title):
            atomic = self._token_index.get(tok)
            if atomic is not None and (group is None or ATOMIC_TO_GROUP[atomic] == group):
                return atomic
        return None

    # ── размеры (D-0.36) ─────────────────────────────────────────────────────────────────────
    def size_scale_for(self, category_key: str | None, group_key: str | None) -> SizeScale | None:
        """Шкала размера карточки — из `size_scale` атомика (D-52); у атомика без оси размера
        (шапки, сумки, колготки) шкалы нет и метка остаётся текстом. Атомика нет — по группе,
        иначе одежда. Отдельно от `map_size`, потому что коннектор с диапазонами в фиде
        (Спортмастер: «44-46») раскладывает метку по членам шкалы сам."""
        if category_key is not None:
            return ATOMIC_SIZE_SCALE.get(category_key)
        return _GROUP_FALLBACK_SCALE.get(group_key or "", SizeScale.APPAREL)

    def map_size(
        self, label: str, category_key: str | None, group_key: str | None
    ) -> ItemSize | None:
        """Метка фида → `ItemSize` по таблице коннектора для шкалы карточки (`size_scale_for`);
        нераспознанная метка — None, на экране она остаётся текстом."""
        scale = self.size_scale_for(category_key, group_key)
        if scale is None:
            return None
        return self._size_tables[scale].get(normalize_size_label(label))

    # ── ключ карточки ────────────────────────────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        """Карточка = модель × цвет. Дефолт: `group_key` сети + цвет из `param[Цвет]`;
        коннекторы без цвета в параметрах переопределяют."""
        base = raw.group_key or raw.id
        color = raw.param("Цвет")
        return f"{base}:{normalize_text(color)}" if color else base

    def grouping_key(self, raw: RawOffer) -> str:
        """Ключ ПЕРВОГО прохода: что вообще может оказаться одной карточкой. Совпадает с ключом
        карточки везде, кроме магазинов со склейкой цветов: там первый проход собирает все цвета
        модели, а `regroup` решает, какие из них одна карточка, и каждой даёт свой
        `product_key`."""
        return self.product_key(raw)

    def regroup(self, groups: dict[str, list[RawOffer]]) -> dict[str, list[RawOffer]]:
        """Второй проход по уже собранным группам — для склейки вариантов цвета (D-0.38).

        `product_key` видит один оффер и решения «эти три цвета одна футболка, а четвёртый
        другая модель» принять не может: для этого нужно видеть группу целиком. Дефолт ничего не
        меняет; переопределяет магазин, у которого цвет — отдельный оффер (Ostin).

        Ключи словаря после этого прохода не значат ничего: `build_products` нормализует
        `groups.values()`, а `external_key` карточки считает `product_key` по её первому офферу.
        """
        return groups

    def legacy_keys(self, group: list[RawOffer]) -> tuple[str, ...]:
        """Ключи, под которыми карточка этой группы могла лежать в базе до смены правила ключа
        (M11). Дефолт — нет: правило ключа у магазина не менялось."""
        return ()

    # ── что показываем ───────────────────────────────────────────────────────────────────────
    def display_title(self, raw: RawOffer) -> str:
        """Название карточки. Дефолт — как в фиде; магазин, который пишет цвет хвостом названия
        («Джемпер с декором, Серый»), хвост снимает: цвет живёт в `attrs`, а склеенная карточка
        с чужим цветом в заголовке врала бы."""
        return raw.title

    def description_of(self, raw: RawOffer) -> str | None:
        """Описание для экрана товара. Дефолт — нет: `<description>` в фидах чаще пусто или
        рекламная болванка на весь магазин. Включает его конкретный коннектор."""
        return None

    def materials_of(self, raw: RawOffer) -> list[str]:
        """Материалы для строки «Состав» экрана товара (`attrs.materials`). Дефолт —
        `param[Материал]`; магазин, у которого параметр называется иначе (ЭКОНИКА: «Материал
        верха»), переопределяет."""
        return _unique(raw.params.get("Материал", []))

    def gallery(self, group: list[RawOffer]) -> list[str]:
        """Кадры карточки: все кадры первого оффера, затем по одному кадру с каждого следующего
        (склеенная карточка показывает и другие цвета), без повторов и не больше `MAX_PICTURES`.

        У магазина, где оффер — это размер, кадры у всех офферов одни и те же, и правило сводится
        к «кадры первого» (повторы отсекаются)."""
        out: list[str] = []
        for i, offer in enumerate(group):
            for url in offer.pictures if i == 0 or not out else offer.pictures[:1]:
                if url not in out:
                    out.append(url)
                    if len(out) >= MAX_PICTURES:
                        return out
        return out

    # ── нормализация карточки ────────────────────────────────────────────────────────────────
    def normalize(self, group: list[RawOffer]) -> NormalizedProduct:
        """Группа офферов одного `product_key` → карточка. Ветка и исключения проверяются
        до маппинга; исключённая карточка возвращается с `exclusion_reason`, чтобы отчёт снятия
        видел причины, а слой данных её не импортировал."""
        if not group:
            raise ValueError("normalize(): empty group")
        head = group[0]
        branch = self.branch_of(head)
        exclusion: str | None = None
        category_key: str | None = None
        group_key: str | None = None
        node_category_key: str | None = None
        if branch is None:
            exclusion = "branch"
        else:
            exclusion = self.is_excluded(head)
        if exclusion is None:
            resolved = self.resolve_category(head)
            category_key, group_key = resolved.category_key, resolved.group_key
            node_category_key = resolved.node_category_key
            if resolved.ignored:
                exclusion = f"ignored_node:{self.node_label(head)}"
            elif category_key in EXCLUDED_ATOMICS:
                # D-0.43: не наш ассортимент в магазинных лентах. Категорию снимаем вместе с
                # карточкой — узел такой карточки не должен попасть в очередь модератора.
                exclusion = f"excluded_category:{category_key}"
                category_key = group_key = node_category_key = None

        skus = self.build_skus(group, category_key, group_key) if self.has_sizes else []
        best = self._best_offer(group)
        price = min(s.price for s in (_available(skus) or skus)) if skus else best.price
        old_price = _old_price_for(group, price, best)
        # L-2: число фото у карточки ограничено — каждое это скачивание в медиа-воркере.
        # Только http(s) (security 07.10, L-1): строку без схемы `storage.url()` принял бы за ключ
        # нашего бакета и подписал бы ссылку на чужой приватный объект.
        pictures = [u for u in self.gallery(group) if u.lower().startswith(("http://", "https://"))]
        erid = next((o.erid for o in group if o.erid), None)
        attrs = ProductAttrs(
            branch=branch,
            color=head.param("Цвет"),
            color_rgb=head.attrs.get("color_rgb"),
            materials=self.materials_of(head),
            season=head.param("Сезон"),
            colors=_unique([o.param("Цвет") or "" for o in group]),
            head_frames=head_frames(pictures, head),
            audience=self.audience_of(head) if branch == "kids" else None,
        )
        product = NormalizedProduct(
            external_key=self.product_key(head),
            title=self.display_title(head),
            vendor=head.vendor,
            category_key=category_key,
            group_key=group_key,
            external_category_id=self.node_id(head),
            external_category_path=self.node_label(head),
            price=price,
            old_price=old_price,
            pictures=list(pictures),
            attrs=attrs,
            has_sizes=self.has_sizes and any(s.size_label for s in skus),
            out_url=head.url if skus else best.url,
            destination_url=head.destination_url if skus else best.destination_url,
            erid=erid,
            available=any(o.available for o in group),
            skus=skus,
            exclusion_reason=exclusion,
            content_hash="",
            node_category_key=node_category_key,
            description=self.description_of(head),
            legacy_keys=self.legacy_keys(group),
        )
        product.content_hash = content_hash(product)
        return product

    def build_skus(
        self, group: Iterable[RawOffer], category_key: str | None, group_key: str | None
    ) -> list[NormalizedSku]:
        skus: list[NormalizedSku] = []
        seen: set[str] = set()
        for offer in group:
            if offer.id in seen:
                continue
            seen.add(offer.id)
            label = (offer.param("Размер") or "").strip()
            skus.append(
                NormalizedSku(
                    external_id=offer.id,
                    size_label=label,
                    size=self.map_size(label, category_key, group_key) if label else None,
                    stock=offer.stock,
                    price=offer.price,
                    out_url=offer.url,
                    available=offer.available,
                )
            )
        return skus

    @staticmethod
    def _best_offer(group: list[RawOffer]) -> RawOffer:
        """Представитель группы для цены и ссылки без SKU: доступный с минимальной ценой."""
        candidates = [o for o in group if o.available] or group
        return min(candidates, key=lambda o: o.price)


def _available(skus: list[NormalizedSku]) -> list[NormalizedSku]:
    return [s for s in skus if s.available]


def _old_price_for(group: list[RawOffer], price: int, best: RawOffer | None = None) -> int | None:
    """`oldprice` того оффера, что дал цену карточки; равный или меньший цены — не скидка
    (у Zarina `oldprice` стоит у всех, реальная скидка у части), в данных остаётся None.

    Представитель (`best`) проверяется первым: у склеенной карточки Ostin (M11) цвета одной цены
    могут нести разные `oldprice`, и перечёркнутая цена чужого цвета была бы враньём о скидке."""
    ranked = sorted(group, key=lambda o: o.price)
    if best is not None:
        ranked.insert(0, best)
    for offer in ranked:
        if offer.price == price:
            if offer.old_price is not None and offer.old_price > price:
                return offer.old_price
            return None
    return None


def _unique(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        v = v.strip()
        if v and v not in out:
            out.append(v)
    return out


def head_frames(pictures: list[str], head: RawOffer) -> int:
    """Сколько первых кадров галереи — кадры представителя. `gallery()` кладёт их первыми, так
    что это длина ведущего отрезка из его картинок; дальше начинаются другие цвета."""
    own = set(head.pictures)
    n = 0
    for url in pictures:
        if url not in own:
            break
        n += 1
    return n


def content_hash(product: NormalizedProduct) -> str:
    """sha256 значимых полей карточки — идемпотентный upsert: тот же хэш, строку не трогаем."""
    payload = {
        "external_key": product.external_key,
        "title": product.title,
        "vendor": product.vendor,
        "category_key": product.category_key,
        "group_key": product.group_key,
        "node_category_key": product.node_category_key,
        "external_category_id": product.external_category_id,
        "description": product.description,
        "price": product.price,
        "old_price": product.old_price,
        "pictures": product.pictures,
        "attrs": product.attrs.as_dict(),
        "has_sizes": product.has_sizes,
        "out_url": product.out_url,
        "destination_url": product.destination_url,
        "erid": product.erid,
        "available": product.available,
        "exclusion_reason": product.exclusion_reason,
        "skus": [
            {
                "external_id": s.external_id,
                "size_label": s.size_label,
                "size": s.size.value if s.size else None,
                "stock": s.stock,
                "price": s.price,
                "out_url": s.out_url,
                "available": s.available,
            }
            for s in product.skus
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
