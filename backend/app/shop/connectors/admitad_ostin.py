"""O'STIN через Admitad (программа 78693): разбор — 20-feeds-ostin-loverepublic.md.

Первый магазин с детским (D-0.37) и первый со склейкой цветов (D-0.38). Три отличия от
Finn Flare, каждое продиктовано фидом:

1. **Узел — это `param[Товарная группа]`, а не ветка дерева.** В дереве 468 узлов, и 445 женских
   офферов из 2 172 лежат прямо в корне «ЖЕНЩИНЫ», ещё 268 в «ЖЕНЩИНЫ / ОДЕЖДА»: решать по
   дереву значило бы отправить треть каталога в очередь модератора одним узлом «ЖЕНЩИНЫ».
   Товарная группа — готовый словарь на 34 значения, заполненный у ВСЕХ офферов.
2. **Ветка берётся из корня дерева** («ЖЕНЩИНЫ» → `main`, «ДЕВОЧКИ» и «МАЛЬЧИКИ» → `kids`,
   «МУЖЧИНЫ» отбрасывается, D-0.19). Детская ветка мапится в атомики группы KIDS: одна и та же
   товарная группа «Футболки» — это `TOPS_TSHIRTS` у женщин и `KIDS_TOPS` у детей, поэтому
   детская категория считается переводом взрослой (`_KIDS_BY_GROUP`), а не вторым словарём:
   иначе словарь из 30 строк пришлось бы держать в двух экземплярах и синхронизировать руками.
3. **Размеры непригодны как SKU**: `param[Размер]` есть у четверти каталога и лежит строкой
   «42,44,46,48» без остатков. `has_sizes = False`, на экране товара «Размеры на сайте магазина».

Склейка цветов (D-0.38). Вариант цвета — отдельный оффер: `group_id` в фиде нет, общее у
вариантов только база `vendorCode` до дефиса (`OWNK01036AO02-95` и `-14`). Вслепую склеивать
нельзя — на живом фиде у 355 групп из 949 внутри разные узлы дерева, у 88 разные цены, у 55
разные названия. Поэтому карточкой становится подгруппа, совпавшая по трём полям: товарная
группа, цена и название без хвоста «, Цвет». Узлом здесь работает ИМЕННО товарная группа, а не
ветка дерева: в дереве есть цветовые узлы («Чёрные брюки», «Белые», «Бежевые»), и сверка по
дереву разводила бы ровно те варианты, ради которых склейка и делается.
"""

from __future__ import annotations

from typing import ClassVar

from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.base import (
    EXCLUDED_ATOMICS,
    CategoryResolution,
    StoreConnector,
    normalize_text,
)
from app.shop.dto import Branch, NetworkKey, Placement, RawOffer

# Параметр фида, который у этого магазина играет роль узла.
GROUP_PARAM = "Товарная группа"

# Товарные группы, которые не импортируются целиком (D-0.35). Словами названия такое ловится не
# всегда: «Бандо с завязками» это купальник, а стоп-слова в нём нет.
EXCLUDED_GROUPS: frozenset[str] = frozenset({"белье", "плавки, купальники"})

# Взрослый атомик → детский. Детских атомиков всего семь и они намеренно крупные (D-83 §2),
# поэтому перевод идёт по ГРУППЕ взрослого атомика, а исключения — поимённо.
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


class AdmitadOstinConnector(StoreConnector):
    key: ClassVar[str] = "admitad_ostin"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "78693"
    display_name: ClassVar[str] = "O'STIN"
    # Обе ленты: ветка каждой карточки — в `attrs.branch`, лента выбирается по ней.
    placement: ClassVar[Placement] = "both"
    has_sizes: ClassVar[bool] = False

    branch_roots: ClassVar[dict[str, Branch]] = {
        "женщины": "women",
        "девочки": "kids",
        "мальчики": "kids",
    }

    # Ключ — `param[Товарная группа]`; значение — взрослый атомик (уточняется словом названия
    # внутри его группы) или ключ ГРУППЫ (атомик только из названия), или None = не импортируем.
    # Детская ветка получает перевод этого же значения (`kids_atomic`).
    category_map: ClassVar[dict[str, str | None]] = {
        # Верх
        "Футболки": "TOPS_TSHIRTS",
        "Майки, топы": "TOPS_TOPS",
        "Блузки": "TOPS_SHIRTS",
        "Рубашки": "TOPS_SHIRTS",
        "Джемперы": "TOPS_SWEATERS",
        "Толстовки": "TOPS_HOODIES",
        # Жакеты и пиджаки: свой атомик с 22.09 (D-0.17, владелец). Раньше узел стоял группой
        # `TOPS`, и 61 карточка (46 женских, 15 детских) висела в очереди модератора. Кардиганы
        # и толстовки из этого же узла по-прежнему уточняются словом названия.
        "Жакеты, пиджаки": "OUTERWEAR_BLAZERS",
        # Низ
        "Брюки": "BOTTOMS_PANTS",  # «джинсы», «шорты», «легинсы» уточняют внутри группы
        "Юбки": "BOTTOMS_SKIRTS",
        "Шорты": "BOTTOMS_SHORTS",
        # Платья
        "Платья": "DRESSES_DRESSES",
        # Верхняя одежда
        "Куртки": "OUTERWEAR_JACKETS",
        "Ветровки": "OUTERWEAR_RAINCOATS",
        "Плащи": "OUTERWEAR_RAINCOATS",
        "Пальто": "OUTERWEAR_COATS",
        "Пуховики": "OUTERWEAR_PUFFERS",
        "Жилеты": "OUTERWEAR_VESTS",
        "Ультралайты": "OUTERWEAR_JACKETS",  # лёгкие утеплённые куртки, так и названы в фиде
        "Кожа, мех": "OUTERWEAR",  # куртка / бомбер / плащ — только по слову названия
        "Брюки, комбинезоны ВО": "OUTERWEAR",  # «ВО» = верхняя одежда, детские утеплённые брюки
        # Обувь
        "Обувь для активного отдыха": "FOOTWEAR_SNEAKERS",
        "Кроссовки": "FOOTWEAR_SNEAKERS",
        "Ботинки": "FOOTWEAR_BOOTS",
        "Туфли": "FOOTWEAR_SHOES",
        "Туфли летние": "FOOTWEAR_SANDALS",  # шлёпанцы, вьетнамки, сабо
        # Сумки и аксессуары
        "Сумки": "BAGS_BAGS",  # «рюкзак» → BAGS_BACKPACKS
        "Головные уборы": "ACC_HATS",
        "Шарфы": "ACC_SCARVES",
        "Ремни": "ACC_BELTS",
        "Солнечные очки": "ACC_GLASSES",
        "Украшения": "ACC_JEWELRY",
        # Домашнее
        "Домашняя одежда": "UNDER_SLEEPWEAR",
        "Носки, колготки": "UNDER_TIGHTS",  # носки снимает стоп-слово, колготки остаются
        # Осознанно не импортируем: атомика нет и в ленте им не место.
        "Аксессуары для волос": None,
        "Косметика и парфюмерия": None,
    }

    # ── узел = товарная группа ───────────────────────────────────────────────────────────────
    def product_group(self, raw: RawOffer) -> str | None:
        value = (raw.param(GROUP_PARAM) or "").strip()
        return value or None

    def node_key(self, raw: RawOffer) -> str | None:
        group = self.product_group(raw)
        return normalize_text(group) if group else None

    def node_id(self, raw: RawOffer) -> str | None:
        """Ключ узла для CRM — ветка + товарная группа. Ветка в ключе обязательна: без неё
        «Футболки» были бы одной строкой карты на женское и детское, а атомики у них разные, и
        AUTO-строка перебивалась бы на каждой карточке."""
        group = self.product_group(raw)
        if not group:
            return None
        root = raw.category_path[0] if raw.category_path else "?"
        return f"{root}|{group}"[:60]

    def node_label(self, raw: RawOffer) -> str | None:
        group = self.product_group(raw)
        root = raw.category_path[0] if raw.category_path else None
        if not group:
            return super().node_label(raw)
        return f"{root} / {group}" if root else group

    # ── категория ────────────────────────────────────────────────────────────────────────────
    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        node = self.node_key(raw)
        if node is None or node not in self._category_map:
            return CategoryResolution(None, None, None, False)
        adult = self.resolution_for(self._category_map[node], raw.title)
        if self.branch_of(raw) != "kids" or adult.ignored:
            return adult
        if adult.category_key in EXCLUDED_ATOMICS:
            # D-0.43 проверяется по ВЗРОСЛОМУ атомику: детские серьги и колготки после перевода
            # стали бы `KIDS_ACCESSORIES` и `KIDS_CLOTHING` и проскочили бы правило. Карточка
            # всё равно не импортируется, переводить её незачем.
            return adult
        atomic = kids_atomic(adult.category_key)
        node_atomic = kids_atomic(adult.node_category_key)
        # Группа-подсказка для очереди модератора у детской ветки всегда одна: KIDS.
        group = "KIDS" if (atomic or node_atomic or adult.group_key) else None
        return CategoryResolution(atomic, group, node_atomic, False)

    # ── исключения ───────────────────────────────────────────────────────────────────────────
    def is_excluded(self, raw: RawOffer) -> str | None:
        group = self.product_group(raw)
        if group and normalize_text(group) in EXCLUDED_GROUPS:
            return f"excluded_group:{group}"
        return super().is_excluded(raw)

    # ── склейка цветов (D-0.38) ──────────────────────────────────────────────────────────────
    def grouping_key(self, raw: RawOffer) -> str:
        """Первый проход — база артикула: все цвета модели в одну кучу."""
        return _vendor_parts(raw)[0]

    def product_key(self, raw: RawOffer) -> str:
        """Ключ карточки — полный артикул её представителя (цвет с наименьшим кодом). Цена в
        ключ не входит намеренно: у Ostin 70 % каталога со скидкой, и ключ с ценой пересоздавал
        бы карточку при каждом изменении цены, теряя сохранённые пользователями."""
        return raw.attrs.get("vendor_code") or raw.id

    def regroup(self, groups: dict[str, list[RawOffer]]) -> dict[str, list[RawOffer]]:
        out: dict[str, list[RawOffer]] = {}
        for offers in groups.values():
            buckets: dict[tuple[str, str, int], list[RawOffer]] = {}
            for offer in offers:
                key = (
                    self.node_key(offer) or "",
                    normalize_text(self.display_title(offer)),
                    offer.price,
                )
                buckets.setdefault(key, []).append(offer)
            for bucket in buckets.values():
                # Представитель — цвет с наименьшим кодом артикула: его фото становятся обложкой,
                # его артикул — ключом карточки. Сортировка, а не «первый в фиде», чтобы ключ не
                # уезжал от перестановки офферов в выгрузке.
                bucket.sort(key=lambda o: (_vendor_parts(o)[1], o.id))
                out[self.product_key(bucket[0])] = bucket
        return out

    def display_title(self, raw: RawOffer) -> str:
        """Название без хвоста «, Цвет»: карточка несёт все цвета подгруппы, и «, Серый» в
        заголовке был бы враньём для остальных."""
        return strip_color_tail(raw.title, raw.param("Цвет"))


def _vendor_parts(raw: RawOffer) -> tuple[str, str]:
    """Артикул → (база модели, код цвета). У всех 5 022 офферов живого фида ровно один дефис;
    артикула нет → базой становится id оффера, и склеивать его не с чем."""
    code = (raw.attrs.get("vendor_code") or "").strip()
    if not code:
        return raw.id, ""
    base, _, color = code.partition("-")
    return base or raw.id, color


def strip_color_tail(title: str, color: str | None) -> str:
    """«Джемпер с декором, Серый» + цвет «Серый» → «Джемпер с декором». Хвост снимается только
    если он РАВЕН цвету из параметров: «Набор заколок, 2 шт.» так не обрежется."""
    if not color:
        return title
    head, sep, tail = title.rpartition(",")
    if sep and normalize_text(tail) == normalize_text(color):
        return head.strip() or title
    return title
