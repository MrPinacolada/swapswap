"""Спортмастер через Admitad (программа 14647, подключение одобрено 23.09).

Четвёртый магазин и первый НЕ одёжный: из 21 797 офферов фида одежда и обувь — примерно треть,
остальное снаряжение (трансмиссия, палатки, гантели, клюшки). Отсюда три отличия от предыдущих
коннекторов, каждое продиктовано фидом:

1. **Дерева нет.** `category_path` у каждого оффера ровно один узел — товарный тип («Куртки»,
   «Брюки», «Кроссовки»), 292 штуки, без корней «Женщинам» / «Детям». Значит, ветку по корню
   (D-0.19) взять неоткуда, и её приходится брать из `param[Пол]` + `param[Возраст]` — см.
   `branch_of`. Это ЕДИНСТВЕННОЕ место, где мы отступаем от правила «ветка по дереву»: правило
   существует ради унисекс-носков и шапок, которые лежат в женской ветке, и здесь та же логика
   воспроизведена вручную (унисекс остаётся).

2. **Незнакомый узел не импортируется, а не уходит в очередь модератора.** У остальных магазинов
   неизвестный узел — это новая категория одежды, и очередь модератора ровно для неё. Здесь
   неизвестный узел почти всегда снаряжение: отправь мы их в очередь, она получила бы больше
   шести тысяч карточек с палатками и велосипедными цепями за одно снятие. Узлы при этом не
   пропадают молча — каждый виден в отчёте снятия как `ignored_node:<имя>` со своим числом, и
   новая одежда в этом списке находится глазами (см. `resolve_category`).

3. **Размеры приходят одной строкой на карточку и без остатков** («42,44,46,48,50»,
   «44-46,48-50», «39,40,42.5», «146-152,158-164», «46/R», «Без размера»). Владелец 23.09:
   «надо распарсивать их размеры и показывать по нормальному» — строка раскладывается в SKU
   (`build_skus`), по одному на размер НАШЕЙ шкалы, а не на токен фида:
   - диапазон «44-46» / «146-152» → все члены шкалы карточки внутри границ («44», «46»);
     границы вне шкалы отпадают («56-58» → только «56»), диапазон целиком вне шкалы остаётся
     меткой без `size` («60-62» видно, но не фильтруется);
   - половинка обуви «42.5» → метка «42.5», `size = SHOE_42` (человек с 42.5 ищет 42 или 43,
     и половинка честно показана как есть);
   - «46/R», «54/32» (размер + длина брюк) → метка как в фиде, `size` по числу до косой;
   - буквы S…XL → та же сетка, что у Finn Flare;
   - «Без размера» / «Б/р» → SKU не заводится, карточка идёт как без размеров;
   - детская обувь в сантиметрах стельки («15.2,16.5,17.8,19») — вся строка метками без
     `size`: числа те же, что у размеров 16…25, и «19» здесь не размер 19.
   Остатков по размерам фид не даёт, поэтому `stock = None` у всех SKU: «наличие неизвестно»
   читается лентой и фильтром как «есть» (`_in_stock`), а не как «нет» — иначе фильтр «Мой
   размер» вычеркнул бы весь Спортмастер. Это и есть принятая цена: наличие конкретного размера
   фид не подтверждает, страница магазина — подтверждает. Но `available="false"` оффера фид
   даёт, и он уходит в каждый SKU (M10): снятие пишет таким SKU `stock = 0`, а карточка без
   единого доступного SKU становится SOLD_OUT.

Карточка = один оффер: `group_id` в фиде нет, `vendorCode` уникален у всех 21 797 офферов, цвет
уже сидит в названии («Куртка женская Demix, Черный»). Склейки цветов (D-0.38) здесь поэтому нет.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import ClassVar

from app.models.enums import SIZE_SCALE_MEMBERS, ItemSize, SizeScale
from app.shop.connectors.base import (
    CategoryResolution,
    StoreConnector,
    kids_resolution,
    normalize_size_label,
    normalize_text,
)
from app.shop.dto import Audience, Branch, NetworkKey, NormalizedSku, Placement, RawOffer

# ── размеры ──────────────────────────────────────────────────────────────────────────────────


def _scale_numbers(scale: SizeScale) -> list[tuple[int, ItemSize]]:
    """Члены шкалы как числа: `APPAREL_44` → 44, `KIDS_H_146` → 146 — по ним раскладываются
    диапазоны фида. Порядок — как в enum (по возрастанию)."""
    return [(int(m.value.rsplit("_", 1)[1]), m) for m in SIZE_SCALE_MEMBERS[scale]]


def _numeric_table(scale: SizeScale) -> dict[str, ItemSize]:
    return {str(n): m for n, m in _scale_numbers(scale)}


# Буквенная сетка магазина → наша числовая: та же таблица, что у Finn Flare (D-0.36).
_APPAREL_LETTERS: dict[str, ItemSize] = {
    "XS": ItemSize.APPAREL_42,
    "S": ItemSize.APPAREL_44,
    "M": ItemSize.APPAREL_46,
    "L": ItemSize.APPAREL_48,
    "XL": ItemSize.APPAREL_50,
    "2XL": ItemSize.APPAREL_52,
    "XXL": ItemSize.APPAREL_52,
    "3XL": ItemSize.APPAREL_54,
    "XXXL": ItemSize.APPAREL_54,
    "4XL": ItemSize.APPAREL_56,
}
# «Без размера» и его сокращения: SKU не заводим, карточка идёт как без размеров.
_NO_SIZE: frozenset[str] = frozenset({"БЕЗ РАЗМЕРА", "Б/Р", "ONE SIZE", "ONESIZE", "UNI"})
_NUM = r"\d+(?:[.,]\d+)?"
_RANGE_RE = re.compile(rf"^({_NUM})-({_NUM})$")
_HALF_RE = re.compile(r"^(\d+)[.,]5$")
_SLASH_RE = re.compile(r"^(\d+)/\S+$")  # «46/R», «54/32» — размер и длина брюк
# Детская обувь у Спортмастера часто в сантиметрах стельки («15.2,16.5,17.8,19,20.3»): числа
# лежат в том же диапазоне, что размеры 16…25, и «19» здесь — 19 см, а не размер 19. Признак
# сантиметров — хоть одна дробь не «.5»; тогда вся строка остаётся метками без `size`.
_CM_RE = re.compile(r"^\d+[.,](?!5$)\d+$")

# `param[Пол]` приходит двумя значениями: аудитория («Женщины», «Мальчики,Девочки») и крой
# («женский», «унисекс»). Решает АУДИТОРИЯ: у 309 мужских карточек крой стоит «унисекс», и по
# крою они уехали бы в женскую ленту.
_AUDIENCE: frozenset[str] = frozenset({"женщины", "мужчины", "девочки", "мальчики"})
_WOMEN: frozenset[str] = frozenset({"женщины", "девочки"})
_KIDS_AGES: frozenset[str] = frozenset({"дети", "малыши"})


def audience(raw: RawOffer) -> frozenset[str]:
    """Аудитория карточки из `param[Пол]`: {«женщины»}, {«мальчики», «девочки»}, пусто (унисекс
    без указания). Значения-крои («женский», «унисекс») сюда не попадают — они не аудитория."""
    out: set[str] = set()
    for value in raw.params.get("Пол", []):
        for part in normalize_text(str(value)).split(","):
            token = part.strip()
            if token in _AUDIENCE:
                out.add(token)
    return frozenset(out)


class AdmitadSportmasterConnector(StoreConnector):
    key: ClassVar[str] = "admitad_sportmaster"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "14647"
    display_name: ClassVar[str] = "Спортмастер"
    # Обе ленты: ветка каждой карточки — в `attrs.branch`, лента выбирается по ней.
    placement: ClassVar[Placement] = "both"
    has_sizes: ClassVar[bool] = True

    size_map: ClassVar[dict[str, ItemSize]] = {
        **_APPAREL_LETTERS,
        **_numeric_table(SizeScale.APPAREL),
    }
    shoe_size_map: ClassVar[dict[str, ItemSize]] = _numeric_table(SizeScale.SHOE)
    kids_height_map: ClassVar[dict[str, ItemSize]] = _numeric_table(SizeScale.KIDS_HEIGHT)
    kids_shoe_map: ClassVar[dict[str, ItemSize]] = _numeric_table(SizeScale.KIDS_SHOE)

    # Ключ — имя единственного узла фида; значение — ВЗРОСЛЫЙ атомик (уточняется словом названия
    # внутри его группы) или ключ ГРУППЫ, или None = узел знаем и не импортируем. Детская ветка
    # получает перевод того же значения (`kids_atomic`), поэтому словарь один.
    #
    # В словаре только одежда, обувь и то, что носят: снаряжение сюда не попадает и отсекается
    # самим фактом отсутствия (см. §2 шапки модуля). Узлы, которые в словаре стоят явным `None`,
    # — это те, где название звучит одеждой, но вещью не является: их держим поимённо, чтобы
    # следующий читатель не решил, что их забыли.
    category_map: ClassVar[dict[str, str | None]] = {
        # ── Верх ────────────────────────────────────────────────────────────────────────────
        "Футболки": "TOPS_TSHIRTS",
        "Футболки, поло": "TOPS_TSHIRTS",
        "Толстовки, худи, свитшоты": "TOPS_HOODIES",
        "Рубашки": "TOPS_SHIRTS",
        "Джемперы, свитеры": "TOPS_SWEATERS",
        "Лонгсливы": "TOPS_TSHIRTS",
        # ── Низ ─────────────────────────────────────────────────────────────────────────────
        "Брюки": "BOTTOMS_PANTS",
        "Шорты": "BOTTOMS_SHORTS",
        "Шорты, велосипедки": "BOTTOMS_SHORTS",
        "Легинсы": "BOTTOMS_LEGGINGS",
        "Тайтсы": "BOTTOMS_LEGGINGS",
        "Юбки": "BOTTOMS_SKIRTS",
        # ── Платья ──────────────────────────────────────────────────────────────────────────
        "Платья, туники": "DRESSES_DRESSES",
        "Платья": "DRESSES_DRESSES",
        # ── Верхняя одежда ──────────────────────────────────────────────────────────────────
        "Куртки": "OUTERWEAR_JACKETS",
        "Жилеты": "OUTERWEAR_VESTS",
        "Ветровки": "OUTERWEAR_RAINCOATS",
        "Пуховики": "OUTERWEAR_PUFFERS",
        "Утепленные комбинезоны, костюмы": "OUTERWEAR_JACKETS",
        "Комбинезоны, полукомбинезоны": "OUTERWEAR_JACKETS",
        "Зимние комбинезоны,  костюмы": "OUTERWEAR_JACKETS",  # двойной пробел — так в фиде
        # ── Обувь ───────────────────────────────────────────────────────────────────────────
        "Кроссовки": "FOOTWEAR_SNEAKERS",
        "Кеды": "FOOTWEAR_SNEAKERS",
        "Ботинки": "FOOTWEAR_BOOTS",
        "Сапоги": "FOOTWEAR_BOOTS",
        "Полуботинки": "FOOTWEAR_BOOTS",
        # ── Знаем и не импортируем ──────────────────────────────────────────────────────────
        # Владелец 23.09 вычеркнул целыми пластами: спортивная обувь не для улицы, вся сумочная
        # группа, все головные уборы и очки. Держим их здесь поимённо, а не удаляем строки:
        # незнакомый узел у этого коннектора и так не импортируется (см. `resolve_category`), но
        # тогда «Сандалии» читались бы как забытые, и следующий читатель завёл бы их обратно.
        "Сандалии": None,
        "Шлепанцы": None,
        "Аквашуз": None,
        "Чешки": None,
        "Бутсы": None,
        "Слипоны": None,
        "Туфли": None,
        "Балетки": None,
        "Рюкзаки": None,
        "Сумки": None,
        "Кошельки и косметички": None,
        "Шапки": None,
        "Бейсболки": None,
        "Панамы": None,
        "Головные уборы": None,
        "Балаклавы": None,
        "Балаклавы, капюшоны": None,
        "Солнцезащитные очки": None,
        "Шарфы и гейторы": None,
        "Перчатки, варежки": None,
        # Звучит одеждой, вещью не является или не наш ассортимент.
        "Носки": None,  # D-0.43; стоп-слово в названии сняло бы и так, но узел честнее
        "Носки, гетры": None,
        "Гамаши": None,
        "Аксессуары": None,  # 199 карточек «всего понемногу»: от шнурков до чехлов
        "Вся форма": None,  # игровая форма команд, размерная сетка своя
        "Джерси": None,
        "Костюмы": None,  # спортивный костюм это не комбинезон и не верхняя одежда
        "Костюмы, спортивные комбинезоны": None,
        "Перчатки": None,  # вратарские и атлетические, не зимние
        "Перчатки атлетические": None,
        "Перчатки для фитнеса": None,
        "Повязки": None,
        "Напульсники": None,
        "Стельки": None,
        "Шнурки": None,
        "Украшения для обуви": None,
        "Средства по уходу за обувью": None,
        "Спортивные топы": None,  # спортивный бра
        "Топы бра спортивные": None,
        "Ремни": None,  # у Спортмастера это стропы и тросы, а не ремни к брюкам
        "Дорожные сумки и аксессуары": None,
        "Рюкзаки, сумки, чехлы": None,  # чехлы для инвентаря вперемешку с рюкзаками
        "Рюкзаки и сумки": None,
        "Сумки, рюкзаки": None,
        "Сумки и чехлы": None,
        "Сумки на пояс": None,
        "Мешки для обуви": None,
        "Мешки для мокрых вещей": None,
        "Одежда": None,  # узел-помойка на пять карточек
        "Обувь": None,
    }

    # D-0.35 словом названия: плавательные шорты лежат в обычных «Шортах», а не в «Плавках», и
    # узловое исключение их не видит. 27 карточек на живом фиде — женские и для мальчиков.
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset(
        {"плавательные", "плавательный", "плавательная", "плавательное"}
    )

    # ── ветка: из параметров, а не из дерева ─────────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        """`param[Возраст]` + `param[Пол]` → ветка. None = карточку не берём.

        Взрослые: женское и унисекс идут в женскую ленту (D-0.19 — унисекс-шапки и носки лежат
        там же у всех магазинов), чисто мужское отбрасывается. Дети: берём и девочек, и
        мальчиков — детская лента не делится по полу (как у Ostin, где обе детские ветки
        сходятся в атомики KIDS).
        """
        ages = {normalize_text(str(v)) for v in raw.params.get("Возраст", [])}
        aud = audience(raw)
        if ages & _KIDS_AGES:
            return "kids"
        if ages and "взрослые" not in ages:
            return None
        if not aud:
            return "women"  # унисекс без указания аудитории
        return "women" if aud & _WOMEN else None

    def audience_of(self, raw: RawOffer) -> Audience | None:
        """Аудитория детской карточки → пол вещи (план ленты 25.09, Ф3): только девочки — GIRL,
        только мальчики — BOY, обе — UNISEX; без указания — не знаем. До 25.09 аудитория
        выбрасывалась после выбора ветки."""
        kids = audience(raw) & {"девочки", "мальчики"}
        if kids == {"девочки", "мальчики"}:
            return "UNISEX"
        if kids == {"девочки"}:
            return "GIRL"
        if kids == {"мальчики"}:
            return "BOY"
        return None

    # ── размеры (владелец 23.09) ─────────────────────────────────────────────────────────────
    def build_skus(
        self, group: Iterable[RawOffer], category_key: str | None, group_key: str | None
    ) -> list[NormalizedSku]:
        """Строка `param[Размер]` одного оффера → SKU по размерам нашей шкалы (см. §3 шапки).
        Карточка = оффер, поэтому в группе он один; `stock = None` у всех — фид остатков по
        размерам не даёт. `external_id` = id оффера + метка: уникальность на карточку держит
        `uq_shop_sku_product_external`, и повторное снятие переписывает SKU по этим ключам."""
        offers = list(group)
        if not offers:
            return []
        head = offers[0]
        raw = (head.param("Размер") or "").strip()
        if not raw:
            return []
        scale = self.size_scale_for(category_key, group_key)
        tokens = [t.strip() for t in raw.split(",") if t.strip()]
        if any(_CM_RE.match(t) for t in tokens):
            scale = None  # сантиметры стельки: метки как есть, без размера (см. `_CM_RE`)
        skus: list[NormalizedSku] = []
        seen: set[str] = set()
        for token in tokens:
            if normalize_size_label(token) in _NO_SIZE:
                continue
            for label, code in self.expand_size(token, scale):
                if label in seen:
                    continue
                seen.add(label)
                skus.append(
                    NormalizedSku(
                        external_id=f"{head.id}:{label}",
                        size_label=label,
                        size=code,
                        stock=None,
                        price=head.price,
                        out_url=head.url,
                        # M10: остатка нет, но `available="false"` у оффера есть — и это
                        # единственное, что фид говорит про наличие. Без него `stock = None`
                        # читался «в наличии», и распроданное шло в ленту и в «Мой размер».
                        available=head.available,
                    )
                )
        return skus

    def expand_size(self, token: str, scale: SizeScale | None) -> list[tuple[str, ItemSize | None]]:
        """Один токен фида → (метка, размер шкалы) по одному на размер; нераспознанное — одна
        пара с меткой как есть и `None` (видно на экране, не фильтруется)."""
        as_is: list[tuple[str, ItemSize | None]] = [(token, None)]
        if scale is None:
            return as_is
        table = self._size_tables[scale]
        direct = table.get(normalize_size_label(token))
        if direct is not None:
            return [(token, direct)]
        if (m := _HALF_RE.match(token)) and scale is not SizeScale.KIDS_SHOE:
            # Половинки есть у взрослой обуви; в детской «16.5» — сантиметры, не размер.
            return [(token, table.get(m.group(1)))]
        if m := _SLASH_RE.match(token):
            return [(token, table.get(m.group(1)))]
        if m := _RANGE_RE.match(token):
            lo = float(m.group(1).replace(",", "."))
            hi = float(m.group(2).replace(",", "."))
            inside: list[tuple[str, ItemSize | None]] = [
                (str(n), code) for n, code in _scale_numbers(scale) if lo <= n <= hi
            ]
            return inside or as_is
        return as_is

    # ── категория ────────────────────────────────────────────────────────────────────────────
    def node_id(self, raw: RawOffer) -> str | None:
        """Ключ узла для CRM — ветка + имя узла. Ветка обязательна: `categoryId` у женских и
        мужских «Курток» общий, а у детских свой, и без ветки решение модератора по женскому
        узлу переклеивало бы детские карточки."""
        node = raw.category_path[0] if raw.category_path else None
        if not node:
            return None
        branch = self.branch_of(raw) or "?"
        return f"{branch}|{node}"[:60]

    def node_label(self, raw: RawOffer) -> str | None:
        node = raw.category_path[0] if raw.category_path else None
        if not node:
            return super().node_label(raw)
        branch = self.branch_of(raw)
        return f"{'Детям' if branch == 'kids' else 'Женщинам'} / {node}"

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        node = self.node_key(raw)
        if node is None or node not in self._category_map:
            # Незнакомый узел = снаряжение (§2 шапки модуля): не импортируем, но в отчёте снятия
            # он виден поимённо как `ignored_node:<имя>` — новая одежда там найдётся.
            return CategoryResolution(None, None, None, True)
        adult = self.resolution_for(self._category_map[node], raw.title)
        # Детская ветка — перевод взрослого разрешения (D-0.40, `kids_resolution` в base).
        return kids_resolution(adult) if self.branch_of(raw) == "kids" else adult
