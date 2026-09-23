"""Контракт раздела «Магазины» в CRM (D-0.36, 08-ui-final §1.5 строка `admin` и §3).

Зеркало на клиенте — `frontend-admin/src/api/shop.ts`; правится в том же коммите.

Список магазинов строится по реестру коннекторов (`app/shop/registry.py::CONNECTORS`), а не по
`shop_stores`: коннектор, который ни разу не снимался, тоже должен быть виден — иначе модератор
не узнает, что ему есть что запускать. Поэтому у строки два «включено»: `env_disabled` (из
`SHOP_DISABLED_CONNECTORS`, D-0.34, сильнее всего) и `enabled` (флаг CRM в `shop_stores`, null
пока строки нет).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, field_validator

from app.models.enums import ShopCategoryMapStatus, ShopNetwork, ShopPlacement
from app.schemas.category import CategoryGroupRead, CategoryRead


def _upper_str(value: Any) -> Any:
    # Тело PATCH принимает `main|kids|both` (как в ТЗ раздела), в базе и ответе — `MAIN|…`.
    return value.strip().upper() if isinstance(value, str) else value


PlacementIn = Annotated[ShopPlacement, BeforeValidator(_upper_str)]


class AdminShopProductCounts(BaseModel):
    """Карточки магазина по статусам (`ShopProductStatus`). Нули у магазина без строки."""

    active: int = 0
    unmapped: int = 0
    hidden: int = 0
    sold_out: int = 0
    # D-0.46: сколько активных карточек с двумя и более кадрами уже получили порядок от нейронки
    # и сколько их всего (гейт BA 22.09: счётчик в CRM, без нового экрана).
    frames_analyzed: int = 0
    frames_eligible: int = 0
    # D-0.48: обработка КАДРОВ (превью + полоса). Единица — кадр, а не карточка: карточка с одним
    # готовым фото из шести не готова ни для галереи, ни для примерки. `media_pending` — сколько
    # карточек ещё ждут обработки (подпись «осталось N карточек»). `media_dead` — кадры, которые
    # не скачались `shop_sync_service.MEDIA_DEAD_AFTER` раз (мёртвая ссылка в фиде): входят в
    # «всего» и в «осталось», прогресс без них до 100 % не дойдёт, и это число объясняет почему.
    media_done: int = 0
    media_total: int = 0
    media_pending: int = 0
    media_dead: int = 0


class AdminShopStoreRow(BaseModel):
    connector_key: str
    network: ShopNetwork
    display_name: str
    external_id: str
    placement: ShopPlacement
    # D-0.34: выключен окружением. Сильнее CRM: при true PATCH `enabled=true` отвечает 409.
    env_disabled: bool
    # Флаг CRM из `shop_stores.enabled`; null — магазин ещё ни разу не снимался (строки нет).
    enabled: bool | None
    store_id: int | None
    # Имя магазина по данным сети (после первого снятия); до того — `display_name` коннектора.
    name: str | None
    last_sync_at: datetime | None
    # `SyncStats.as_json()` как есть: счётчики, `excluded_by_reason`, `unmapped_nodes`, `error`.
    last_sync_stats: dict[str, Any] | None
    counts: AdminShopProductCounts
    cities: list[str]
    # Узлы `shop_category_map` в PENDING — размер очереди на решение по этому магазину.
    pending_nodes: int
    # D-0.45: широкий логотип (из сети, автоматически) — шапка экрана магазина. Знака нет.
    logo_wide_url: str | None = None
    # D-0.48: выпущен ли магазин в ленту (необратимо) и кто это сделал.
    ready_for_feed: bool = False
    ready_for_feed_at: datetime | None = None
    # Состояние прогона «обработать все фото»: `null` — ни разу не запускали; иначе
    # `{status: running|paused|done, cursor, queued, started_at, updated_at, ...}`.
    media_backfill: dict[str, Any] | None = None


class AdminShopMediaBackfillIn(BaseModel):
    """D-0.48: что сделать с прогоном «обработать все фото». `start` — с начала каталога (и
    заново даёт шанс кадрам, которые в прошлый раз не скачались), `stop` — пауза, `resume` —
    с того же места."""

    action: Literal["start", "stop", "resume"]


class AdminShopStorePatch(BaseModel):
    """Частичное обновление того, что правится из CRM (D-0.28: города; флаг; размещение).
    Всё, что приходит из сети (юрлицо, ИНН, пометка), отсюда не правится."""

    enabled: bool | None = None
    cities: list[str] | None = Field(default=None, max_length=50)
    placement: PlacementIn | None = None
    # D-0.48: выпуск магазина в ленту. Только `true` — `false` отвечает 409 (см. `patch_store`),
    # повторный `true` идемпотентен. Поле в том же PATCH, что остальное: отдельная ручка ради
    # одного булева значения развела бы CRM-аудит на два разных пути.
    ready_for_feed: bool | None = None

    @field_validator("cities")
    @classmethod
    def _clean_cities(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        out: list[str] = []
        for raw in value:
            city = raw.strip()
            if city and city not in out:
                out.append(city)
        return out


class AdminShopSyncOut(BaseModel):
    queued: bool


class AdminShopCategoryMapRow(BaseModel):
    id: int
    store_id: int
    connector_key: str
    display_name: str
    external_category_id: str
    external_path: str | None
    category_key: str | None
    status: ShopCategoryMapStatus
    decided_by: int | None
    decided_at: datetime | None
    updated_at: datetime
    # Сколько карточек магазина пришло из этого узла (любого статуса) и до 5 их названий —
    # модератору, чтобы решать по товарам, а не по имени узла.
    products_count: int
    examples: list[str]


class AdminShopCategoryMapOut(BaseModel):
    """Страница очереди + справочник для селекта атомика (те же группы и атомики, что в
    `GET /categories`, D-44; размерные шкалы CRM тут не нужны)."""

    rows: list[AdminShopCategoryMapRow]
    total: int
    page: int
    limit: int
    groups: list[CategoryGroupRead]
    categories: list[CategoryRead]


class AdminShopCategoryMapDecideIn(BaseModel):
    """`category_key` — наш атомик → MANUAL; null → IGNORED («не показывать»)."""

    category_key: str | None = Field(default=None, max_length=40)

    @field_validator("category_key")
    @classmethod
    def _clean_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        key = value.strip().upper()
        return key or None


class AdminShopCategoryMapDecideOut(BaseModel):
    row: AdminShopCategoryMapRow
    # Сколько карточек узла сменили статус/категорию прямо сейчас (следующее снятие всё равно
    # пройдёт по узлу заново — это число для тоста, не для отчётности).
    products_affected: int


class AdminShopFramesOut(BaseModel):
    """Порядок кадров от нейронки (D-0.46): бюджет из CRM и расход за московские сутки
    (владелец 23.09: «сколько в сутки готов тратить»). Деньги в долларах — так считает и
    Anthropic, и владелец («10 баксов в сутки»)."""

    budget_usd: float | None
    spent_today_usd: float
    in_flight_positions: int
    # Сколько активных карточек с галереей ещё без порядка кадров (по всем магазинам).
    pending_positions: int
    # Гонять ли: бюджет > 0, либо бюджет не задан и включён env-флаг.
    active: bool
    env_enabled: bool
    # Верхняя оценка одной позиции — для подсказки «≈ N позиций в сутки при этом бюджете».
    position_usd: float
    model: str


class AdminShopFramesIn(BaseModel):
    # null — не задан (env-флаг и потолок позиций, как раньше); 0 — остановить; потолок 1 000 $
    # в сутки — защита от опечатки, а не от намерения (весь каталог стоит около 74 $).
    budget_usd: float | None = Field(default=None, ge=0, le=1_000)
