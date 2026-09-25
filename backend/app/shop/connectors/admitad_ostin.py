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
   детская категория считается переводом взрослой (`kids_atomic` в `base`), а не вторым словарём:
   иначе словарь из 30 строк пришлось бы держать в двух экземплярах и синхронизировать руками.
3. **Размеры непригодны как SKU**: `param[Размер]` есть у четверти каталога и лежит строкой
   «42,44,46,48» без остатков. `has_sizes = False`, на экране товара «Размеры на сайте магазина».

Склейка цветов (D-0.38). Вариант цвета — отдельный оффер: `group_id` в фиде нет, общее у
вариантов только база `vendorCode` до дефиса (`OWNK01036AO02-95` и `-14`). Вслепую склеивать
нельзя — на живом фиде у 355 групп из 949 внутри разные узлы дерева, у 55 разные названия.
Поэтому карточкой становится подгруппа, совпавшая по двум полям: товарная группа и название без
хвоста «, Цвет». Узлом здесь работает ИМЕННО товарная группа, а не ветка дерева: в дереве есть
цветовые узлы («Чёрные брюки», «Белые», «Бежевые»), и сверка по дереву разводила бы ровно те
варианты, ради которых склейка и делается.

Ключ карточки (M11, план ленты 25.09) — база артикула + отпечаток (товарная группа, название),
без цвета и без цены. До 25.09 ключом был полный артикул цвета с наименьшим кодом, а цена
делила подгруппы: скидка на один цвет или уход младшего цвета из фида давали НОВУЮ карточку,
старая через две ночи становилась «РАСПРОДАНО» у всех, кто её сохранил, а модель снова шла в
ленту новинкой. Цена поэтому из склейки ушла: у 88 групп из 949 цвета стоят по-разному, и
карточка показывает цену и ссылку своего представителя (см. `_best_offer`). Прежние ключи
карточка несёт в `legacy_keys` — снятие переименовывает старую строку, а не заводит новую.
"""

from __future__ import annotations

import hashlib
from typing import ClassVar

from app.shop.connectors.base import (
    SEGMENT_AUDIENCE,
    CategoryResolution,
    StoreConnector,
    kids_resolution,
    normalize_text,
)
from app.shop.dto import Audience, Branch, NetworkKey, Placement, RawOffer

# Параметр фида, который у этого магазина играет роль узла.
GROUP_PARAM = "Товарная группа"

# Товарные группы, которые не импортируются целиком (D-0.35). Словами названия такое ловится не
# всегда: «Бандо с завязками» это купальник, а стоп-слова в нём нет.
EXCLUDED_GROUPS: frozenset[str] = frozenset({"белье", "плавки, купальники"})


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

    def audience_of(self, raw: RawOffer) -> Audience | None:
        """Корень детской ветки и есть пол: «Девочки» / «Мальчики» (план ленты 25.09, Ф3)."""
        if not raw.category_path:
            return None
        return SEGMENT_AUDIENCE.get(normalize_text(raw.category_path[0]))

    # ── категория ────────────────────────────────────────────────────────────────────────────
    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        node = self.node_key(raw)
        if node is None or node not in self._category_map:
            return CategoryResolution(None, None, None, False)
        adult = self.resolution_for(self._category_map[node], raw.title)
        # Детская ветка — перевод взрослого разрешения (D-0.40, `kids_resolution` в base).
        return kids_resolution(adult) if self.branch_of(raw) == "kids" else adult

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
        """Ключ карточки (M11) — база артикула модели + отпечаток её подгруппы (товарная группа и
        название без цвета). Одинаков у всех цветов подгруппы, поэтому не зависит ни от того,
        какой цвет сейчас младший, ни от цены: скидка, новый или ушедший цвет карточку не
        пересоздают. Меняется только если магазин переименовал модель или перенёс её в другую
        товарную группу — это уже другая карточка и по склейке."""
        return f"{_vendor_parts(raw)[0]}~{_bucket_digest(self._bucket_of(raw))}"

    def _bucket_of(self, raw: RawOffer) -> tuple[str, str]:
        return self.node_key(raw) or "", normalize_text(self.display_title(raw))

    def regroup(self, groups: dict[str, list[RawOffer]]) -> dict[str, list[RawOffer]]:
        out: dict[str, list[RawOffer]] = {}
        for offers in groups.values():
            buckets: dict[tuple[str, str], list[RawOffer]] = {}
            for offer in offers:
                buckets.setdefault(self._bucket_of(offer), []).append(offer)
            for bucket in buckets.values():
                # Представитель — цвет с наименьшим кодом артикула: его фото становятся обложкой.
                # Сортировка, а не «первый в фиде», чтобы обложка не уезжала от перестановки
                # офферов в выгрузке (и не оплачивала заново разметку кадров D-0.46).
                bucket.sort(key=lambda o: (_vendor_parts(o)[1], o.id))
                out[self.product_key(bucket[0])] = bucket
        return out

    def legacy_keys(self, group: list[RawOffer]) -> tuple[str, ...]:
        """M11: до 25.09 ключом карточки был полный артикул младшего цвета её подгруппы, а
        подгруппы ещё и делились по цене. Каждый артикул группы мог быть таким ключом."""
        return tuple(dict.fromkeys(o.attrs.get("vendor_code") or o.id for o in group))

    @staticmethod
    def _best_offer(group: list[RawOffer]) -> RawOffer:
        """Цена и ссылка карточки — представителя (обложка его же), пока он в продаже; иначе
        первого доступного цвета. Не «самый дешёвый», как в базе: после M11 цвета одной
        карточки могут стоить по-разному, и обложка одного цвета с ценой и ссылкой другого
        привела бы человека в магазине не к той вещи."""
        return next((o for o in group if o.available), group[0])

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


def _bucket_digest(bucket: tuple[str, str]) -> str:
    """Короткий стабильный отпечаток (товарная группа, название): в ключе карточки нужен не текст,
    а его неизменность. 12 hex-знаков на подгруппы одной модели — коллизий не бывает."""
    return hashlib.sha256("|".join(bucket).encode("utf-8")).hexdigest()[:12]


def strip_color_tail(title: str, color: str | None) -> str:
    """«Джемпер с декором, Серый» + цвет «Серый» → «Джемпер с декором». Хвост снимается только
    если он РАВЕН цвету из параметров: «Набор заколок, 2 шт.» так не обрежется."""
    if not color:
        return title
    head, sep, tail = title.rpartition(",")
    if sep and normalize_text(tail) == normalize_text(color):
        return head.strip() or title
    return title
