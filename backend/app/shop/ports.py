"""Контракт между пакетом коннекторов (`app/shop/networks`, `app/shop/connectors`, `registry`,
`sync`) и воркером снятия фидов (`workers/shop.py` + `services/shop_sync_service.py`).

Воркер написан ПРОТИВ ЭТОГО ФАЙЛА, а не против реального пакета: коннекторы писались параллельно,
и здесь зафиксировано ровно то, что воркер читает. Стыковка после merge сводится к сверке имён и
полей ниже с `dto.py` / `registry.py` / `sync.py`; если реальный пакет отдаёт свои dataclass'ы с
теми же полями, менять воркер не нужно, потому что он обращается только к атрибутам.

Что воркер использует и как:

- `NormalizedProduct` целиком ложится в `shop_products` (поле в поле, см. `apply_products`);
  `group_key` НЕ хранится (колонки нет) и нужен только коннектору для склейки вариантов,
  `node_category_key` тоже не хранится — из него считается колонка `category_from_title`.
- `content_hash` считается коннектором по нормализованной карточке ВМЕСТЕ с SKU: воркер при
  совпадении хэша не трогает ни поля, ни SKU, только `last_seen_at`/`missing_streak`/статус.
- `exclusion_reason` не пустой → карточка не импортируется (D-0.35: бельё, купальники и т.д.);
  если она уже есть в базе с прошлых снятий, уходит в HIDDEN. Значение — короткий код причины
  (`underwear`, `swimwear`, `branch`, …), по нему считается `excluded_by_reason` в отчёте.
- `category_key is None` → карточка UNMAPPED, узел `(external_category_id, external_category_path)`
  попадает в `shop_category_map` со статусом PENDING (если записи нет) и в `unmapped_nodes` отчёта.
- `SyncReport`: воркер читает только `offers_total` (число сырых строк фида до склейки; у Finn
  Flare строка = размер, поэтому оно больше числа карточек). Остальные счётчики он считает сам по
  списку карточек, чтобы отчёт не зависел от того, что именно коннектор решил посчитать.
- `StoreInfo` целиком ложится в `shop_stores` (кроме `tariffs`: колонки нет, идёт в лог на INFO
  одной строкой без секретов).

Сеть — только внутри адаптера (`NetworkAdapter.fetch_store` / `fetch_catalog`); воркер HTTP не
делает и секретов сетей не видит.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.core.config import Settings
from app.models.enums import ItemSize, ShopNetwork, ShopPlacement

# Сырая строка фида (Admitad YML `offer`, GdeSlon `offer` из search.xml) — непрозрачна для воркера,
# её понимает только `build_products` соответствующего коннектора.
RawOffer = Any


@dataclass(frozen=True, slots=True)
class NormalizedSku:
    """Размер внутри карточки → строка `shop_skus`."""

    external_id: str
    size_label: str
    size: ItemSize | None = None
    stock: int | None = None
    price: int | None = None
    out_url: str | None = None
    # M10: размер снят с продажи по фиду (`available="false"`). Колонки в `shop_skus` нет —
    # снятие пишет такому SKU `stock = 0`, и все читатели наличия видят «нет».
    available: bool = True


@dataclass(frozen=True, slots=True)
class NormalizedProduct:
    """Карточка = модель × цвет (D-0.34) → строка `shop_products`. Рубли целые (Notes #5)."""

    external_key: str
    title: str
    vendor: str | None
    category_key: str | None
    group_key: str | None
    external_category_id: str | None
    external_category_path: str | None
    price: int
    old_price: int | None
    pictures: Sequence[str]
    attrs: Mapping[str, Any]
    has_sizes: bool
    out_url: str
    destination_url: str | None
    erid: str | None
    available: bool
    skus: Sequence[NormalizedSku]
    exclusion_reason: str | None
    content_hash: str
    # Описание товара для экрана товара; None у магазинов, которые его не отдают (см. `dto.py`).
    description: str | None = None
    # Атомик, который даёт САМ узел фида (словарь коннектора). None = узел даёт только группу,
    # и атомик (если он есть в `category_key`) пришёл из слова названия — тогда AUTO-строку на
    # узел заводить нельзя, иначе соседи по узлу унаследуют чужую категорию (QA 21.09, дефект 2).
    node_category_key: str | None = None
    # M11: прежние ключи этой же карточки — строка с таким ключом переименовывается, а не
    # заводится новая (см. `dto.NormalizedProduct.legacy_keys`).
    legacy_keys: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class StoreInfo:
    """Что сеть знает о магазине → строка `shop_stores` (кроме `tariffs`)."""

    external_id: str
    name: str
    legal_name: str | None = None
    inn: str | None = None
    site_url: str | None = None
    logo_url: str | None = None
    ad_mark_text: str | None = None
    erid_default: str | None = None
    tariffs: Any = None


@dataclass(slots=True)
class SyncReport:
    """Отчёт `build_products`. Воркер читает `offers_total`; остальное — для лога коннектора."""

    offers_total: int = 0
    excluded_by_reason: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@runtime_checkable
class StoreConnector(Protocol):
    """`app/shop/connectors/<key>.py`. Воркер читает атрибуты; адаптер сети строится из кредов
    `Settings` фабрикой `registry.adapter_for(connector, settings)` (стык 21.09), у коннектора
    его нет: креды живут в конфиге, а не в коде магазина."""

    key: str
    network: ShopNetwork
    external_id: str
    placement: ShopPlacement


class NetworkAdapter(Protocol):
    """`app/shop/networks/<network>.py`. Единственное место с HTTP и секретами сети.
    Методы принимают внешний id магазина в сети; каталог отдаётся async-итератором (Admitad
    парсит файл потоково, GdeSlon листает страницы), воркер собирает его в список сам."""

    async def fetch_store(self, store_external_id: str) -> StoreInfo: ...

    # `feeds` — выбор фидов программы (`connectors.base.StoreConnector.feed_names`, 06.10). Воркер
    # передаёт его, только когда коннектор задал выбор: адаптер без аргумента читает основной фид.
    def fetch_catalog(
        self, store_external_id: str, *, feeds: Sequence[str] | None = None
    ) -> AsyncIterator[RawOffer]: ...

    async def aclose(self) -> None: ...


AdapterFor = Callable[[StoreConnector, Settings], NetworkAdapter]


# `app/shop/sync.py::build_products(connector, raw_offers) -> (products, report)`.
BuildProducts = Callable[
    [StoreConnector, Iterable[RawOffer]],
    tuple[Sequence[NormalizedProduct], SyncReport],
]
# `app/shop/registry.py::enabled_connectors(settings)` — коннекторы минус
# `settings.shop_disabled_connector_keys`.
EnabledConnectors = Callable[[Settings], Sequence[StoreConnector]]


@dataclass(frozen=True, slots=True)
class ShopPackage:
    """Точка стыковки: воркер получает пакет коннекторов ОДНИМ объектом (реальный — через
    `workers/shop.py::load_shop_package`, в тестах — фейк с in-memory продуктами)."""

    connectors: Mapping[str, StoreConnector]
    enabled_connectors: EnabledConnectors
    build_products: BuildProducts
    adapter_for: AdapterFor
