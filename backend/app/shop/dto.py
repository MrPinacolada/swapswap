"""Чистые dataclass'ы слоя Shop: сырой оффер сети, нормализованная карточка, SKU, карточка
магазина, отчёт о снятии. Никаких ORM-типов: слой данных пишется параллельно и зеркалит эти
поля в `shop_*`-таблицах (19-feed-mapping.md §2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.models.enums import ItemSize

NetworkKey = Literal["admitad"]
Placement = Literal["main", "kids", "both"]
Branch = Literal["women", "kids"]
# Пол детской вещи по сегменту фида (план ленты 25.09, Ф3): «Девочки» / «Мальчики» / обе.
Audience = Literal["GIRL", "BOY", "UNISEX"]

# Выбор фидов программы (`StoreConnector.feed_names`, `fetch_catalog(feeds=…)`): «все фиды из
# `feeds_info`». Живёт здесь, потому что его читают и коннектор, и адаптер сети, а друг друга они
# не импортируют. Имя фида «*» у Admitad не встречается.
ALL_FEEDS: tuple[str, ...] = ("*",)


@dataclass(slots=True)
class RawOffer:
    """Один `<offer>` сети как есть, до всякой бизнес-логики.

    `group_key` — ключ модели в терминах сети (Admitad: `group_id`), сам по себе ещё не карточка:
    карточку (модель × цвет) собирает `StoreConnector.product_key`.
    `category_path` — имена узлов от корня к листу (дерево `categories` фида); без дерева пусто,
    остаётся только `category_id`.
    `params` — `<param name=…>` фида, значения списком (Материал бывает несколько раз на SKU).
    `attrs` — прочие поля сети, нужные нормализации (rgb цвета, vendorCode, original_picture)."""

    id: str
    group_key: str | None
    title: str
    price: int
    old_price: int | None
    pictures: list[str]
    url: str
    destination_url: str | None
    category_id: str | None
    category_path: tuple[str, ...]
    params: dict[str, list[str]] = field(default_factory=dict)
    attrs: dict[str, str] = field(default_factory=dict)
    vendor: str | None = None
    erid: str | None = None
    available: bool = True
    stock: int | None = None
    # `<description>` фида. Есть не у всех: у Finn Flare и Ostin пусто, у Zarina это один
    # рекламный текст на весь магазин, и только у Love Republic — настоящее описание товара.
    # Поэтому решение «показывать или нет» принимает КОННЕКТОР (`description_of`), а не сеть.
    description: str | None = None

    def param(self, name: str) -> str | None:
        values = self.params.get(name)
        return values[0] if values else None


@dataclass(slots=True)
class NormalizedSku:
    """Размер внутри карточки (`shop_skus`). `size` — наш `ItemSize`, если метка магазина
    распозналась таблицей коннектора (D-0.36); иначе None, а `size_label` показывается как есть."""

    external_id: str
    size_label: str
    size: ItemSize | None
    stock: int | None
    price: int
    out_url: str
    available: bool = True


@dataclass(slots=True)
class ProductAttrs:
    """Атрибуты карточки для ленты и фильтров (19-feed-mapping.md §4). `branch` None только у
    карточки, отброшенной по ветке (она и не импортируется)."""

    branch: Branch | None
    color: str | None = None
    color_rgb: str | None = None
    materials: list[str] = field(default_factory=list)
    season: str | None = None
    # Все цвета карточки (D-0.38): у магазина, где вариант цвета — отдельный оффер, склеенная
    # карточка несёт их списком, а `color` остаётся цветом обложки. У магазина без склейки здесь
    # один цвет или пусто.
    colors: list[str] = field(default_factory=list)
    # Сколько ПЕРВЫХ кадров галереи принадлежат представителю (цвету обложки): у склеенной
    # карточки (D-0.38) за ними идут по одному кадру других цветов. Нужно D-0.46: нейронка
    # переставляет кадры только внутри своего цвета, иначе первым мог бы встать другой цвет, а
    # «В магазин» открывает страницу представителя. У магазина без склейки = длине галереи.
    head_frames: int | None = None
    # Пол детской вещи по сегменту фида (Ostin, SELA, Спортмастер); None у взрослых и там, где
    # сегмента нет. До 25.09 коннекторы его выбрасывали.
    audience: Audience | None = None

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "branch": self.branch,
            "color": self.color,
            "color_rgb": self.color_rgb,
            "materials": list(self.materials),
            "season": self.season,
            "colors": list(self.colors),
            "head_frames": self.head_frames,
        }
        # Ключ только когда значение есть: словарь входит в `content_hash`, и пустой ключ у
        # каждой карточки переписал бы весь каталог (и перепроверку кадров у CDN) одним снятием.
        # Так меняются только детские карточки с сегментом, один раз.
        if self.audience is not None:
            out["audience"] = self.audience
        return out


@dataclass(slots=True)
class NormalizedProduct:
    """Карточка = модель × цвет (`shop_products`).

    `category_key` — наш атомик (`categories.key`) или None, если узел фида не смаплен: такая
    карточка идёт в очередь модератора как `unmapped`, а `group_key` (если известен) подсказывает
    ему группу. `exclusion_reason` заполнен у карточек, которые НЕ импортируются (D-0.35 бельё,
    носки, термобельё, купальники; узлы, помеченные в словаре коннектора как `ignored`).
    `out_url` — партнёрская ссылка БЕЗ subid: subid (хэш сессии) подставляет `shop_service`
    в момент клика (`build_out_url`). `content_hash` — sha256 значимых полей для идемпотентного
    upsert'а: не изменился — строку не трогаем.

    `node_category_key` — атомик, который даёт САМ узел фида (словарь коннектора). None значит
    «узел атомика не даёт»: у Zarina сетевая категория — в лучшем случае группа, и атомик берётся
    из слова названия (19-feed-mapping §3.4). Слой данных по этому полю отличает «узел = атомик»
    (можно завести AUTO-строку на весь узел) от «атомик только у этой карточки» (узел остаётся
    в очереди модератора, соседи по узлу его атомик не наследуют — QA 21.09, дефект 2)."""

    external_key: str
    title: str
    vendor: str | None
    category_key: str | None
    group_key: str | None
    external_category_id: str | None
    external_category_path: str | None
    price: int
    old_price: int | None
    pictures: list[str]
    attrs: ProductAttrs
    has_sizes: bool
    out_url: str
    destination_url: str | None
    erid: str | None
    available: bool
    skus: list[NormalizedSku]
    exclusion_reason: str | None
    content_hash: str
    node_category_key: str | None = None
    # Текст описания товара для экрана товара; None у магазинов, которые его не отдают или
    # отдают рекламную болванку на весь каталог (см. `RawOffer.description`).
    description: str | None = None
    # M11 (план ленты 25.09): ключи, под которыми эта же карточка могла жить в базе раньше. Слой
    # данных, не найдя строки по `external_key`, ищет её по этим ключам и ПЕРЕИМЕНОВЫВАЕТ, а не
    # заводит новую: у строки остаются id, сердца, скипы, шкаф и разметка кадров. В `content_hash`
    # не входит — это не содержимое карточки.
    legacy_keys: tuple[str, ...] = ()

    @property
    def is_importable(self) -> bool:
        return self.exclusion_reason is None


@dataclass(slots=True)
class StoreTariff:
    id: str
    title: str
    rate_type: str | None
    rate: str


@dataclass(slots=True)
class StoreInfo:
    """Карточка магазина в сети (`shop_stores`): юрлицо и ИНН для строки «юрлицо · ИНН» на экране
    магазина и для пометки «Реклама» (D-0.31). `ad_mark_text` — готовый текст пометки, если сеть
    его отдаёт (GdeSlon `tagging_ads`); у Admitad None, строку собирает экран из legal_name/erid."""

    external_id: str
    name: str
    legal_name: str | None
    inn: str | None
    site_url: str | None
    logo_url: str | None
    ad_mark_text: str | None
    erid_default: str | None
    tariffs: list[StoreTariff] = field(default_factory=list)
    kind: str | None = None


@dataclass(slots=True)
class UnmappedNode:
    """Узел фида без записи в словаре коннектора: в очередь модератора (19-feed-mapping.md §3.5)."""

    node: str
    path: str | None
    group_key: str | None
    cards: int = 0
    examples: list[str] = field(default_factory=list)

    def add_example(self, title: str, limit: int = 3) -> None:
        if title and title not in self.examples and len(self.examples) < limit:
            self.examples.append(title)


@dataclass(slots=True)
class SyncReport:
    """Статистика одного снятия каталога (`shop_stores.last_sync_stats`). Счётчики по офферам
    (`offers_*`) и по карточкам (`cards_*`) разделены: у Admitad SKU = размер, карточек в разы
    меньше офферов."""

    connector_key: str
    offers_total: int = 0
    offers_duplicate: int = 0
    offers_dropped_branch: int = 0
    cards_total: int = 0
    cards_mapped: int = 0
    cards_unmapped: int = 0
    cards_excluded: int = 0
    excluded_reasons: dict[str, int] = field(default_factory=dict)
    unmapped_nodes: dict[str, UnmappedNode] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "connector_key": self.connector_key,
            "offers_total": self.offers_total,
            "offers_duplicate": self.offers_duplicate,
            "offers_dropped_branch": self.offers_dropped_branch,
            "cards_total": self.cards_total,
            "cards_mapped": self.cards_mapped,
            "cards_unmapped": self.cards_unmapped,
            "cards_excluded": self.cards_excluded,
            "excluded_reasons": dict(self.excluded_reasons),
            "unmapped_nodes": [
                {
                    "node": n.node,
                    "path": n.path,
                    "group_key": n.group_key,
                    "cards": n.cards,
                    "examples": list(n.examples),
                }
                for n in self.unmapped_nodes.values()
            ],
        }
