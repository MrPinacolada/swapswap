"""Gate31 через Admitad (программа 22489): разбор — 25-feed-gate31.md.

Седьмой магазин Admitad: женская одежда, живой фид 28.09 — 1 475 офферов на 433 страницы
товара, плюс 106 мужских офферов в «Новинках коллекции». Отличия от прочих, каждое продиктовано
фидом:

1. **Параметры по-английски**: `size`, `color`, `gender` вместо «Размер», «Цвет», «Пол». Общая
   нормализация читает русские имена, поэтому коннектор дописывает к офферу русские синонимы
   (`with_ru_params`); исходные имена остаются.
2. **Оффер = размер, `group_id` нет.** Карточка = страница товара у магазина: `/product/<slug>`
   в `ulp` партнёрской ссылки, размер — `variant_id` в query. У одной страницы один цвет, одни
   кадры и одна цена (проверено на всех 433). Одинаковые название и цвет на разных страницах —
   разные переиздания (свои кадры, размеры, цена), это разные карточки.
3. **Ветка по `param[gender]`**: корни «ЖЕНСКОЕ» и «КОЛЛЕКЦИИ» оба женские, а мужское лежит только
   в «Новинках коллекции» и помечено `male`.
4. **Категория из слова названия, узел — запасной.** Названия чистые, тип вещи первым словом
   («Жакет Акита прямого кроя»), а узлы широкие («Жакеты и жилеты» — это и корсеты, «Пальто» —
   и жакеты) или вовсе не про тип («Новинки коллекции»). Аксессуары не берём (владелец 28.09):
   узлы целиком (сумки, шапки, перчатки там вперемешку с мерчем travel-линии) и манишки из
   узлов одежды.
5. **Размеры** — буквы по таблице магазина (XXS = 40 … XL = 50). Джинсы `W27L30` показываются
   нашим размером, пусть примерно (владелец 28.09): два W — один шаг шкалы (`jeans_size`), а
   размеры, сошедшиеся в один, склеиваются. «ONE SIZE» — метка без размера.
6. **Корсеты и боди — не бельё** (владелец 28.09): корсет у магазина — жилет из костюмной
   ткани, боди — топ. Стоп-слова D-0.35 для них сняты (`allowed_title_tokens`), атомик — топ.
7. **Описание настоящее** у всех — показываем, как у Love Republic. Состава в фиде нет.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from typing import ClassVar
from urllib.parse import urlsplit

from app.models.enums import ItemSize, SizeScale
from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.admitad_love_republic import clean_description
from app.shop.connectors.base import CategoryResolution, StoreConnector, normalize_text
from app.shop.dto import (
    Branch,
    NetworkKey,
    NormalizedProduct,
    NormalizedSku,
    Placement,
    RawOffer,
)

# Таблица размеров магазина (gate31.ru, «Размер rus»): XXS 40 … XL 50; XXL в фиде один раз и в
# таблице его нет — следующий шаг шкалы.
_APPAREL: dict[str, ItemSize] = {
    "XXS": ItemSize.APPAREL_40,
    "XS": ItemSize.APPAREL_42,
    "S": ItemSize.APPAREL_44,
    "M": ItemSize.APPAREL_46,
    "L": ItemSize.APPAREL_48,
    "XL": ItemSize.APPAREL_50,
    "XXL": ItemSize.APPAREL_52,
}

# Имя параметра фида → имя, которое читает общая нормализация (`param("Цвет")`, `("Размер")`).
_PARAM_ALIASES: dict[str, str] = {"size": "Размер", "color": "Цвет", "gender": "Пол"}
_MALE = frozenset({"male", "men", "мужской", "мужское"})

# Джинсы: «W27L30», «W27» — обхват талии в дюймах, длина по ноге не про размер.
_JEANS_RE = re.compile(r"^W(\d{2})(?:L\d{2})?$")
_SIZE_ORDER: dict[ItemSize, int] = {s: i for i, s in enumerate(ItemSize)}


class AdmitadGate31Connector(StoreConnector):
    key: ClassVar[str] = "admitad_gate31"
    network: ClassVar[NetworkKey] = "admitad"
    external_id: ClassVar[str] = "22489"
    display_name: ClassVar[str] = "Gate31"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = True

    size_map: ClassVar[dict[str, ItemSize]] = _APPAREL

    branch_roots: ClassVar[dict[str, Branch]] = {"женское": "women", "коллекции": "women"}

    # Ключ — лист дерева. Значение — атомик узла (слово названия перебивает его, §4 шапки) или
    # None = не импортируем. Атомик узла нужен и карте категорий CRM: узел ложится туда AUTO, а
    # не висит в очереди модератора. «Новинок коллекции» в словаре нет намеренно: типа у узла
    # нет, атомик только из названия, а без слова карточка честно уходит в очередь модератора.
    category_map: ClassVar[dict[str, str | None]] = {
        "Блузы и рубашки": "TOPS_SHIRTS",
        "Топы и футболки": "TOPS_TSHIRTS",  # «топ» → TOPS_TOPS словом
        "Свитеры и кардиганы": "TOPS_SWEATERS",
        "Худи и свитшоты": "TOPS_HOODIES",
        "Брюки и джинсы": "BOTTOMS_PANTS",  # «джинсы», «леггинсы» уточняют словом
        "Платья": "DRESSES_DRESSES",
        "Жакеты и жилеты": "OUTERWEAR_BLAZERS",  # «жилет» → OUTERWEAR_VESTS, «корсет» → топ
        "Верхняя одежда": "OUTERWEAR_JACKETS",  # сам узел почти пуст
        "Куртки": "OUTERWEAR_JACKETS",
        "Пальто": "OUTERWEAR_COATS",  # и жакеты: «жакет» уточняет
        "Пальто утепленные": "OUTERWEAR_COATS",
        "Плащи и тренчи": "OUTERWEAR_RAINCOATS",  # «парка» → OUTERWEAR_PUFFERS
        # Аксессуары не берём (владелец 28.09), подарочные сертификаты — не вещь.
        "Аксессуары": None,
        "Шапки и шарфы": None,
        "Сумки и портмоне": None,
        "Другое": None,
        "Сертификат": None,
    }

    # §6 шапки: корсеты и боди магазина — топы.
    allowed_title_tokens: ClassVar[frozenset[str]] = frozenset({"корсет", "корсеты", "боди"})
    extra_lexicon: ClassVar[dict[str, tuple[str, ...]]] = {
        "TOPS_TOPS": ("корсет", "корсеты", "боди"),
    }
    # Манишки лежат в узлах одежды («Жакеты и жилеты», «Новинки»), а это аксессуар — не берём.
    extra_excluded_title_tokens: ClassVar[frozenset[str]] = frozenset({"манишка", "манишки"})

    # ── ветка: мужское по параметру ──────────────────────────────────────────────────────────
    def branch_of(self, raw: RawOffer) -> Branch | None:
        if normalize_text(raw.param("gender") or "") in _MALE:
            return None
        return super().branch_of(raw)

    # ── категория: слово названия, потом узел ────────────────────────────────────────────────
    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Узел «не импортируем» сильнее слова; дальше слово названия по всему лексикону, без
        слова — атомик узла (или очередь модератора, если узла в словаре нет)."""
        node = self.node_key(raw)
        known = node is not None and node in self._category_map
        target = self._category_map[node] if known and node is not None else None
        if known and target is None:
            return CategoryResolution(None, None, None, True)
        title = self.match_title(raw)
        atomic = self.atomic_from_title(title)
        if atomic is None:
            if target is None:
                return CategoryResolution(None, None, None, False)
            return self.resolution_for(target, title)
        node_atomic = target if target in ATOMIC_TO_GROUP else None
        return CategoryResolution(atomic, ATOMIC_TO_GROUP[atomic], node_atomic, False)

    # ── ключ карточки: страница товара ───────────────────────────────────────────────────────
    def product_key(self, raw: RawOffer) -> str:
        return product_slug(raw.destination_url) or raw.id

    # ── параметры и описание ─────────────────────────────────────────────────────────────────
    def normalize(self, group: list[RawOffer]) -> NormalizedProduct:
        return super().normalize([with_ru_params(o) for o in group])

    def description_of(self, raw: RawOffer) -> str | None:
        return clean_description(raw.description)

    # ── размеры: джинсы нашей шкалой ─────────────────────────────────────────────────────────
    def build_skus(
        self, group: Iterable[RawOffer], category_key: str | None, group_key: str | None
    ) -> list[NormalizedSku]:
        """Как в базе, но джинсовые «W27L30» получают наш размер и метку «44» (§5 шапки). W,
        сошедшиеся в один размер, — один SKU: в наличии побеждает доступный. Склеенные размеры
        идут по шкале, остальные — как в фиде."""
        skus = super().build_skus(group, category_key, group_key)
        if self.size_scale_for(category_key, group_key) is not SizeScale.APPAREL:
            return skus
        plain: list[NormalizedSku] = []
        jeans: dict[ItemSize, NormalizedSku] = {}
        for sku in skus:
            size = jeans_size(sku.size_label)
            if size is None:
                plain.append(sku)
                continue
            mapped = dataclasses.replace(sku, size_label=size.value.rsplit("_", 1)[1], size=size)
            held = jeans.get(size)
            if held is None or (mapped.available and not held.available):
                jeans[size] = mapped
        return plain + [sku for _, sku in sorted(jeans.items(), key=lambda kv: _SIZE_ORDER[kv[0]])]


def with_ru_params(raw: RawOffer) -> RawOffer:
    """Оффер с русскими синонимами `size` / `color` / `gender` рядом с исходными (§1 шапки).
    Русское имя, если магазин однажды начнёт его отдавать сам, не перетирается."""
    extra = {
        ru: raw.params[en]
        for en, ru in _PARAM_ALIASES.items()
        if en in raw.params and ru not in raw.params
    }
    if not extra:
        return raw
    return dataclasses.replace(raw, params={**raw.params, **extra})


def jeans_size(label: str) -> ItemSize | None:
    """«W27L30» → APPAREL_44. Два W — один шаг нашей шкалы: W25–26 = 42, W27–28 = 44,
    W29–30 = 46, W31–32 = 48 (посередине между переводом дюймов по таблице магазина и обмерами
    его джинсов, 25-feed-gate31 §4). Не джинсовая метка или размер вне шкалы — None."""
    m = _JEANS_RE.match(label.strip().upper())
    if not m:
        return None
    ru = 42 + 2 * ((int(m.group(1)) - 25) // 2)
    try:
        return ItemSize(f"APPAREL_{ru}")
    except ValueError:
        return None


def product_slug(url: str | None) -> str | None:
    """`https://www.gate31.ru/product/bryuki-ivi?variant_id=1` → `bryuki-ivi`; адрес не страницы
    товара (нет сегмента `product` перед последним) — None."""
    if not url:
        return None
    parts = [p for p in urlsplit(url).path.split("/") if p]
    if len(parts) < 2 or parts[-2] != "product":
        return None
    return parts[-1].lower()
