"""ShopInteraction — пер-юзерный журнал решений по карточкам Shop (план ленты 25.09, S-LOG;
аудит §7, шаг 0). Близнец `item_interactions` для ленты магазинов.

Зачем: без строки «что решила, на какой позиции, как долго смотрела» веса ленты магазинов нечем
калибровать, а учёбе на курсоре нечего сворачивать. `shop_favorites` / `shop_swipe_lefts` для
этого не годятся — это СОСТОЯНИЕ (снятое сердце исчезает без следа, повторный скип перезаписывает
срок), а не журнал решений.

Решения схемы:
- исходы HEART / UNHEART / SKIP / WARDROBE (`ShopInteractionOutcome`). **OUT нет и не будет**:
  уход в магазин живёт только в `shop_out_intents` без товара в открытом виде (M-1/D-60). Строка
  «человек + товар + точное время» рядом с `shop_out_clicks (product_id, subid, created_at)`
  восстанавливала бы связку subid → человек одним джойном — ровно то, что закрывал M-1. Живому
  профилю уход отдаётся эфемерным счётчиком Valkey без `product_id` (`shop_signal_service`);
- пишется ТОЛЬКО при `feed_signals_enabled` (D-127, гард как в `feed_signal_service`), в той же
  транзакции, что само действие;
- `product_id` SET NULL — снятие карточки из каталога не стирает вкусовой факт; `store_id` тоже
  SET NULL; `category_key`/`group_key`/`color_family` — СНИМОК строкой на момент решения
  (атомики ретайрятся, D-71; фид может перемапить карточку);
- `lane` — линия профиля по ТОВАРУ: `ADULT` или `KIDS_SHOP` (ветка `attrs.branch`, по умолчанию
  от размещения магазина — то же правило, что у видимости в ленте). `KIDS_DAROM` здесь не
  встречается, он у вещей Даром;
- телеметрия внимания и позиция — те же имена и типы, что у тела свайпа Даром
  (`SwipeSignalIn`), все NULL у старого клиента; `explore` присылает клиент;
- без unique (user_id, product_id): после срока скрытия товар возвращается в ленту и получает
  второе настоящее решение; ретраи уже применённого вызова строк не дают, потому что строка
  пишется только на настоящую смену состояния (без дедупа в Valkey — см. `shop_signal_service`).

`user_id` CASCADE не срабатывает на удаление аккаунта (оно мягкое) — строки уносит
`retention.purge_deleted_user_signals` после того же grace, что у `item_interactions`.

Ретеншн: строка живёт `interaction_retention_days` (90), позиционные колонки (`position`,
`session_seq`, `explore`) NULL-яются через `interaction_position_ttl_days` (14) — оба прохода в
`workers/retention.py`, НЕ за мастер-флагом: сбор могут выключить, а хранение сверх срока от этого
законнее не станет.
"""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import ShopInteractionOutcome, TasteLane

# Значения — из общей линии профиля (`TasteLane`, H5/K-LEAK): второй перечень линий не заводим.
LANE_ADULT: Final = TasteLane.ADULT.value
LANE_KIDS_SHOP: Final = TasteLane.KIDS_SHOP.value
SHOP_LANES: Final = (LANE_ADULT, LANE_KIDS_SHOP)


class ShopInteraction(Base, IdCreatedMixin):
    __tablename__ = "shop_interactions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL")
    )
    store_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="SET NULL")
    )
    outcome: Mapped[ShopInteractionOutcome] = mapped_column(
        Enum(ShopInteractionOutcome, name="shop_interaction_outcome"), nullable=False
    )
    lane: Mapped[str] = mapped_column(String(16), nullable=False)
    # Снимки на момент решения. NULL у категории — карточка без атомика (в ленту такие не
    # попадают, но сердце из сохранённых на перемапленной карточке возможно).
    category_key: Mapped[str | None] = mapped_column(String(40))
    group_key: Mapped[str | None] = mapped_column(String(40))
    # Семья цвета по правилу источников `shop_features.effective_color` (Sonnet, иначе слово
    # фида при включённом запасном пути); NULL — цвета у товара нет.
    color_family: Mapped[str | None] = mapped_column(String(24))
    # Телеметрия внимания и позиция — зеркало `SwipeSignalIn` (feed-signals §4.1/§12.1).
    dwell_ms: Mapped[int | None] = mapped_column(Integer)
    photo_views: Mapped[int | None] = mapped_column(SmallInteger)
    zoomed: Mapped[bool | None] = mapped_column(Boolean)
    position: Mapped[int | None] = mapped_column(SmallInteger)
    session_seq: Mapped[int | None] = mapped_column(SmallInteger)
    explore: Mapped[bool | None] = mapped_column(Boolean)
    # Внимание (Ф2): второй экран карточки до решения (NULL — старый клиент).
    info_opened: Mapped[bool | None] = mapped_column(Boolean)
    # Снимки для живого профиля (Ф2): ценовая полоса товара на момент решения
    # (`feed_profile.price_band`) и скип под активным фильтром (M14: во вкус с весом ×0,5).
    price_band: Mapped[int | None] = mapped_column(SmallInteger)
    filtered: Mapped[bool | None] = mapped_column(Boolean)
    # Поиск (02.10, 04-architecture.md §6). У строки `SEARCH` (запрос как решение, `product_id`
    # NULL): оси запроса `{"print": [...], "fit": [...], "silhouette": [...], "length": [...]}`,
    # без текста запроса (legal 02.10), без размеров и без числа найденного (security 04.10);
    # категория, группа, семья цвета и ценовая полоса — в обычных колонках-снимках. У решения
    # под активным запросом: `scope_fixed` — какие признаки запрос зафиксировал (`atom`,
    # `color1`, `print`, …): живая свёртка и ночь их такому решению не кредитуют (правило против
    # петли), их несёт только строка `SEARCH`, один раз.
    search_axes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    scope_fixed: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)))
    # Серверный лог выдачи (Ф1, `services/feed_log`) — проставляет сервер из меты отданной страницы:
    # deck_position — сквозной номер карточки среди отданных в сессии, page_seq — номер страницы,
    # explore_propensity, variant, policy_version, client_version, cold_start_variant. Технические
    # поля: NULL-яются через 14 дней вместе с позицией (`POSITION_COLUMNS`).
    deck_position: Mapped[int | None] = mapped_column(SmallInteger)
    page_seq: Mapped[int | None] = mapped_column(SmallInteger)
    explore_propensity: Mapped[float | None] = mapped_column(Float)
    variant: Mapped[str | None] = mapped_column(String(8))
    policy_version: Mapped[str | None] = mapped_column(String(24))
    client_version: Mapped[str | None] = mapped_column(String(20))
    cold_start_variant: Mapped[str | None] = mapped_column(String(16))
    # SWAP 2.0, вертикальная лента (04-feed-vertical-signals.md §5; волна 0, m1). НЕ в
    # `POSITION_COLUMNS`: переживают 14-дневное обнуление. NULL — старый клиент (= колода).
    # Значения валидирует Pydantic, CHECK на эту большую таблицу не ставим (расширение в волнах
    # 2–4 было бы DROP+ADD со сканом).
    ui: Mapped[str | None] = mapped_column(String(8))  # deck | vertical
    # scroll | dismiss у скипа, button | double_tap у сердца
    gesture: Mapped[str | None] = mapped_column(String(12))
    source: Mapped[str | None] = mapped_column(String(16))  # лента, поиск, «Похожие», образ…
    view_ms_total: Mapped[int | None] = mapped_column(Integer)
    returns: Mapped[int | None] = mapped_column(SmallInteger)
    exit: Mapped[str | None] = mapped_column(String(8))  # медленный протяг, флик, пролёт
    photos_total: Mapped[int | None] = mapped_column(SmallInteger)
    info_kind: Mapped[str | None] = mapped_column(String(16))
    # Волна 2 (w2-m1, `11-wave2-spec.md` 5.1): скорость жеста, унёсшего вещь с экрана (pt/с) — по
    # ней весит пролистывание (решение владельца 20.10); строка «почему» на карточке
    # (`look_gap` / `anchor`) — сама влияет на выбор, отношение к ε считается без таких карточек.
    exit_v: Mapped[int | None] = mapped_column(Integer)
    reason_kind: Mapped[str | None] = mapped_column(String(12))

    __table_args__ = (
        CheckConstraint("lane IN ('ADULT', 'KIDS_SHOP')", name="ck_shop_interactions_lane"),
        # Живая свёртка профиля читает «события человека после as_of»; ретеншн удалённых — по
        # ведущей колонке того же индекса.
        Index("ix_shop_interactions_user_created", "user_id", "created_at"),
        # Ретеншн сканирует по времени; created_at монотонен, таблица append-only (как у
        # `item_interactions`).
        Index("ix_shop_interactions_created_brin", "created_at", postgresql_using="brin"),
    )


#: Поля, которые живут 14 дней (legal): позиция, ε и серверный лог выдачи. `lane` сюда НЕ входит:
#: в журнале Shop это ключ линии профиля (товар могут снять, и вывести линию будет не из чего), он
#: живёт со строкой 90 дней — как и снимки категории и магазина.
POSITION_COLUMNS: tuple[str, ...] = (
    "position",
    "session_seq",
    "explore",
    "deck_position",
    "page_seq",
    "explore_propensity",
    "variant",
    "policy_version",
    "client_version",
    "cold_start_variant",
)
