"""The Cultt через Admitad (программа 144624, подключение одобрено 23.09).

Пятый магазин и первый РЕСЕЙЛ: люксовые сумки, обувь и аксессуары с рук (разбор фида —
`23-feed-thecultt.md`). Три вещи, которые отличают его от всех предыдущих коннекторов:

1. **Вещь одна.** Каждый оффер — конкретный экземпляр: `group_id` нет, размер один, цвет один,
   фото одно. Карточка = оффер, ключ карточки — `offer id` (`product_key`), склейки цветов
   (D-0.38) быть не может. Остаток фид не сообщает (`<stock>1` есть у всех, адаптер читает
   `count`, которого нет) — `stock = None` читается лентой как «есть», подтверждает страница
   магазина. Когда вещь продана, она просто исчезает из фида и гаснет по пропускам.

2. **Названия английские и без слова-типа.** Формат «Бренд Модель»: «Prada Triangle», «Gucci
   Shoes», «Hermes Oran». Слово-тип есть у 450 сумок из 4 847 (bag 334, pouch 39, tote 15,
   backpack 4, clutch 2), у обуви только общее «shoes» (716 из 1 047) и единицы мюлей, дерби,
   кроссовок; у аксессуаров (belt, wallet, scarf, cap, sunglasses…) чаще есть, но ≈ 190 карточек
   без него вовсе (keychain, case, tie, headband, model-only). Поэтому дерево из шести корней
   даёт ДЕФОЛТ, а английский `extra_lexicon` уточняет:
   - «Сумки» → `BAGS_BAGS`; backpack → `BAGS_BACKPACKS`; wallet / cardholder / pouch / clutch →
     `BAGS_CLUTCHES`. «Celine Belt» (38 штук) — модель сумки, а не ремень: слово `belt` живёт в
     группе ACCESSORIES и внутри группы BAGS не считается — дефолт `BAGS_BAGS` остаётся.
   - «Обувь» → `FOOTWEAR_SHOES` (люксовый ресейл это лодочки, лоферы, мюли; общее «shoes»
     другого не говорит); sneakers / trainer / runner → `FOOTWEAR_SNEAKERS`, boots / booties →
     `FOOTWEAR_BOOTS`, sandals / slides → `FOOTWEAR_SANDALS`. Слова «ballet» в лексиконе НЕТ
     намеренно: «Loewe Ballet Runner» — кроссовки, и первое слово перебило бы `runner`;
     «Ballet Flats» ловятся по `flats`, а дефолт корня и так `FOOTWEAR_SHOES`.
   - «Аксессуары» и «Украшения» → `None` (владелец 23.09: «из культа надо убрать»). Первая
     редакция брала из аксессуаров ремни, шарфы, кепки и уводила кошельки в `BAGS_CLUTCHES`
     своим `refine_atomic`, а 288 карточек без слова-типа отправляла в очередь модератора; всё
     это снято вместе с корнем — от The Cultt идут только сумки и обувь. «Часы», «Ювелирные
     изделия» → `None` тоже.
   Мужское (464 оффера, `param[Пол] = мужской`) отбрасывается по параметру, а не по корню —
   корней по полу в дереве нет (D-0.19 буквой не выполним, духом да). Детской ветки нет.

3. **Размер только у обуви, одно значение на оффер,** и запятая вперемешку с точкой: «39»,
   «38.5», «38,5», «42,5». Один оффер = один SKU (`build_skus`): метка приводится к точке
   («38.5»), половинка получает нижний целый размер (`SHOE_38`, как у Спортмастера: человек с
   38.5 ищет 38 или 39, а половинка честно показана), таблица обуви — из
   `SIZE_SCALE_MEMBERS[SizeScale.SHOE]` (35…46 после расширения 23.09); «34.5» остаётся
   меткой без `size`. Значение «None» (один оффер) — размера нет.

Цены люксовые: медиана сумок 115 000 ₽, обуви 60 000 ₽, потолок 300 000 ₽. `<oldprice>` у 1 945
офферов (прежняя цена площадки). `<description>` — дубль названия, не включается. `<vendor>` —
бренд (Gucci 971, Louis Vuitton 936, Saint Laurent 746…), в карточку как есть; в названии он и
так первым словом, `display_title` не трогаем. Цвет в `param[Цвет]` строчными («черный»):
словарь цветов ленты регистр понимает.

Живой фид 23.09 (8 137 офферов, 464 мужских отброшены): 7 673 карточки → **5 598 в ленту**,
0 в очередь модератора, 2 075 исключено: `ignored_node:Аксессуары` 1 437, `ignored_node:Украшения`
511, `ignored_node:Часы` 90, `ignored_node:Ювелирные изделия` 37 (владелец 23.09 снял аксессуары
и украшения целиком; до этого 6 377 шли в ленту и 288 в очередь). По атомикам: `BAGS_BAGS`
4 553, `FOOTWEAR_SHOES` 985, `BAGS_CLUTCHES` 42, `FOOTWEAR_SNEAKERS` 15, `BAGS_BACKPACKS` 3;
`FOOTWEAR_BOOTS` и `FOOTWEAR_SANDALS` 0 (слов в фиде нет, лексикон на будущее). SKU: 999 карточек
обуви, 997 с `size`, две «34.5» — меткой.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import ClassVar

from app.models.enums import SIZE_SCALE_MEMBERS, ItemSize, SizeScale
from app.shop.connectors.base import StoreConnector, normalize_text
from app.shop.dto import Branch, NetworkKey, NormalizedSku, Placement, RawOffer

# Таблица обуви — из шкалы целиком (35…46, D-52 + расширение 23.09), а не 36…41 как у Finn
# Flare: у ресейла попадаются и 35, и 45 (женские), мужские отбрасываются веткой раньше.
_SHOES: dict[str, ItemSize] = {
    m.value.rsplit("_", 1)[1]: m for m in SIZE_SCALE_MEMBERS[SizeScale.SHOE]
}
# Половинка «38.5» → нижний целый (SHOE_38). Запятая и точка равноправны: в фиде обе.
_HALF_RE = re.compile(r"^(\d+)[.,]5$")
# Значения `param[Размер]`, которые размером не являются: пусто и литерал «None» (1 оффер).
_NO_SIZE: frozenset[str] = frozenset({"", "none", "-"})


def size_label(raw: str | None) -> str | None:
    """Метка размера фида → метка SKU: «38,5» → «38.5», «39» → «39», «None» / пусто → None."""
    if raw is None:
        return None
    label = raw.strip()
    if normalize_text(label) in _NO_SIZE:
        return None
    return label.replace(",", ".")


_WOMEN = "женский"


class AdmitadTheCulttConnector(StoreConnector):
    key: ClassVar[str] = "admitad_thecultt"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "144624"
    display_name: ClassVar[str] = "The Cultt"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True

    shoe_size_map: ClassVar[dict[str, ItemSize]] = _SHOES

    # Ключ — один из шести корней плоского дерева (у оффера ровно один узел). Значение —
    # дефолтный атомик (уточняется словом внутри его группы), ключ ГРУППЫ (атомик только по
    # слову) или None = не импортируем. См. §2 шапки модуля.
    category_map: ClassVar[dict[str, str | None]] = {
        "Сумки": "BAGS_BAGS",
        "Обувь": "FOOTWEAR_SHOES",
        # Владелец 23.09: аксессуары и украшения от The Cultt не берём (ремни, шарфы, кепки,
        # кошельки — вместе с корнем). Явный None: узел виден в отчёте снятия поимённо.
        "Аксессуары": None,
        "Украшения": None,
        "Часы": None,
        "Ювелирные изделия": None,
    }

    # Английские слова-типы названий («Бренд Модель [Тип]»). `tokens()` режет латиницу так же,
    # как кириллицу (нижний регистр, дефис и точка — границы: «Tri-Pouch» → tri, pouch;
    # «A.P.C. Cap» → a, p, c, cap). Формы ед. и мн. числа там, где в фиде встречаются обе.
    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {
        "BAGS_BAGS": ("bag", "bags", "tote", "shopper"),
        "BAGS_BACKPACKS": ("backpack", "backpacks"),
        # «card holder» двумя словами (3 в фиде) ловится по `holder`; «cards» (игральные) — нет.
        "BAGS_CLUTCHES": ("wallet", "wallets", "cardholder", "holder", "pouch", "clutch"),
        "FOOTWEAR_SNEAKERS": ("sneakers", "sneaker", "trainers", "trainer", "runner", "runners"),
        "FOOTWEAR_BOOTS": ("boots", "boot", "booties"),
        "FOOTWEAR_SANDALS": ("sandals", "sandal", "slides"),
        # Дефолт корня «Обувь» и так FOOTWEAR_SHOES; слова здесь на случай обуви вне корня.
        # «ballet» отсутствует намеренно (см. §2 шапки: «Ballet Runner» — кроссовки).
        "FOOTWEAR_SHOES": (
            "loafers",
            "loafer",
            "pumps",
            "heels",
            "flats",
            "mules",
            "mule",
            "derby",
        ),
    }

    # ── ветка: по `param[Пол]`, корней по полу в дереве нет ──────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        """«женский» → women, всё остальное (464 мужских) не берём. Детской ветки у магазина нет.
        Пустой `Пол` тоже отбрасывается: у 8 137 из 8 137 офферов он заполнен, и пропуск скорее
        сбой фида, чем унисекс."""
        return "women" if normalize_text(raw.param("Пол") or "") == _WOMEN else None

    # ── карточка = оффер ─────────────────────────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        """Ресейл: каждый оффер — единственный экземпляр, `group_id` нет, ключ — `offer id`.
        Дефолтный `id:цвет` был бы верен, но врал бы о причине: цвет тут ничего не различает."""
        return raw.id

    # ── категория: переход wallet / cardholder из аксессуаров в сумки ────────────────────────
    # ── размеры: один оффер = один SKU ───────────────────────────────────────────────────────
    def map_size(
        self, label: str, category_key: str | None, group_key: str | None
    ) -> ItemSize | None:
        """Как в базе, плюс половинка обуви → нижний целый («38.5» / «38,5» → SHOE_38). Только
        для шкалы SHOE: у сумок и аксессуаров оси размера нет (D-52), метка остаётся текстом."""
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
        """`param[Размер]` одного оффера → один SKU с меткой в точечной записи; без размера
        (сумки, аксессуары, «None») SKU не заводится, и карточка идёт как без размеров.
        `external_id` = id оффера: он и есть единица товара. Остаток — как отдал адаптер
        (сегодня None: `count` в фиде нет)."""
        offers = list(group)
        if not offers:
            return []
        head = offers[0]
        label = size_label(head.param("Размер"))
        if label is None:
            return []
        return [
            NormalizedSku(
                external_id=head.id,
                size_label=label,
                size=self.map_size(label, category_key, group_key),
                stock=head.stock,
                price=head.price,
                out_url=head.url,
                available=head.available,
            )
        ]
