"""Zarina через GdeSlon (mid 110385): разбор — 18-gdeslon-zarina.md.

Дерева категорий у сети нет, `param` нет (ни размеров, ни материала), одно фото; карточка =
база артикула до «-» (`FX2603122808-38` → `FX2603122808`, суффикс = цвет), `has_sizes=False`
(на экране «Размеры на сайте магазина»).

Категория. Сетевой `gs_category_id` даёт в лучшем случае ГРУППУ, а слово в названии — атомик
(19-feed-mapping.md §3.4: «у Zarina это основной способ»). По фикстуре `gs_category_id` группу
не гарантирует: в 1924 лежат и джинсы, и юбки, и куртки, в 1931 толстовки и жилеты, в 1926
бельё; таксономия сети не получена (18-gdeslon-zarina.md §5). Поэтому здесь порядок обратный
базовому: сначала слово названия по всему лексикону, и только если слова нет — подсказка группы
из словаря для очереди модератора. Словарь 1924/1931/1926 оставлен как в спеке сборки; когда
сеть пришлёт таксономию, его надо перепроверить.
"""

from __future__ import annotations

from typing import ClassVar

from app.services.category_service import ATOMIC_TO_GROUP
from app.shop.connectors.base import (
    CategoryResolution,
    StoreConnector,
    normalize_text,
    tokens,
)
from app.shop.dto import Branch, NetworkKey, Placement, RawOffer

_MENS_PREFIX = "мужск"  # мужской / мужская / мужские / мужское — 3 оффера на весь каталог


class GdeSlonZarinaConnector(StoreConnector):
    key: ClassVar[str] = "gdeslon_zarina"
    network: ClassVar[NetworkKey] = "gdeslon"
    external_id: ClassVar[str] = "110385"
    display_name: ClassVar[str] = "Zarina"
    placement: ClassVar[Placement] = "main"
    has_sizes: ClassVar[bool] = False

    # gs_category_id → группа-подсказка (см. докстринг модуля: не ограничивает атомик)
    category_map: ClassVar[dict[str, str | None]] = {
        "1924": "TOPS",
        "1931": "BOTTOMS",
        "1926": "DRESSES",
    }

    def branch_of(self, raw: RawOffer) -> Branch | None:
        """Каталог женский; мужское отсекаем по слову в названии (дерева у сети нет)."""
        for tok in tokens(raw.title):
            if tok.startswith(_MENS_PREFIX):
                return None
        return "women"

    def product_key(self, raw: RawOffer) -> str:
        article = raw.attrs.get("article") or raw.group_key
        if not article:
            return raw.id
        return normalize_text(article.split("-", 1)[0]).upper()

    def resolve_category(self, raw: RawOffer) -> CategoryResolution:
        """Слово названия сильнее узла, но узел, помеченный «не импортируем», сильнее слова.

        `node_category_key` почти всегда None: словарь держит ГРУППЫ-подсказки, и атомик
        карточки — это слово названия. Отсюда следствие для слоя данных: соседи по узлу этот
        атомик не наследуют, а решение модератора по узлу их не переклеивает (QA 21.09, дефект 2).
        """
        node = self.node_key(raw)
        known = node is not None and node in self._category_map
        target = self._category_map[node] if known and node is not None else None
        if known and target is None:
            return CategoryResolution(None, None, None, True)
        node_atomic = target if target is not None and target in ATOMIC_TO_GROUP else None
        atomic = self.atomic_from_title(raw.title)
        if atomic is not None:
            return CategoryResolution(atomic, ATOMIC_TO_GROUP[atomic], node_atomic, False)
        if target is None:
            return CategoryResolution(None, None, None, False)
        group = ATOMIC_TO_GROUP[target] if target in ATOMIC_TO_GROUP else target
        return CategoryResolution(node_atomic, group, node_atomic, False)
