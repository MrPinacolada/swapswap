"""SWAP Shop — товары магазинов-партнёров (D-0.36, 19-feed-mapping.md §2).

Товары НЕ в `items`: нет хозяйки, состояния, баллов и статусной машины сделки; есть цена в
рублях и внешняя ссылка. Общее с вещами одно — наша категория `categories.key`, через неё товар
попадает в ту же таксономию, тот же вкус `user_category_taste` и те же фильтры. Всё остальное
живёт здесь с префиксом `shop_`.

Деньги — целые рубли (`Integer`), без копеек и без float (Notes #5). Время — UTC (#8).
Баллов, холдов и сделок у товаров нет (08-ui-final §0): покупка только на сайте магазина.

`shop_out_clicks` без FK на `users`: там только `subid` — партнёрская метка (с D-183 отдельный
псевдоним по ключу `SUBID_KEY`), не `user_id` и не телефон (08-ui-final §0: «user_id и телефон
никогда не уходят в партнёрскую ссылку»).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    DDL,
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import (
    ItemSize,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)


class ShopStore(Base, IdCreatedMixin):
    """Магазин в конкретной сети — одна строка на коннектор (D-0.32). Код коннектора живёт в
    `app/shop/connectors/<connector_key>.py`; строка хранит то, что правится из CRM (города,
    включён/выключен) и то, что приходит из сети (юрлицо, ИНН, пометка рекламы)."""

    __tablename__ = "shop_stores"

    # Ключ коннектора в реестре (`admitad_finn_flare`, `admitad_gate31`). Совпадает с элементом
    # `SHOP_DISABLED_CONNECTORS` (D-0.34) — сравнение по lower/strip делает `Settings`.
    connector_key: Mapped[str] = mapped_column(String(60), nullable=False)
    network: Mapped[ShopNetwork] = mapped_column(
        Enum(ShopNetwork, name="shop_network"), nullable=False
    )
    # id программы (Admitad campaign) или магазина (GdeSlon shop) в сети — для запроса фида.
    external_id: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Экран магазина (08-ui-final §2.3, экран 14): строка «юрлицо · ИНН».
    legal_name: Mapped[str | None] = mapped_column(String(300))
    inn: Mapped[str | None] = mapped_column(String(12))
    site_url: Mapped[str | None] = mapped_column(String(500))
    logo_url: Mapped[str | None] = mapped_column(String(500))
    # Готовая строка пометки «Реклама · <рекламодатель>» (D-0.31); erid по умолчанию для товаров,
    # у которых своего нет.
    ad_mark_text: Mapped[str | None] = mapped_column(String(300))
    erid_default: Mapped[str | None] = mapped_column(String(60))
    # Логотип у нас в S3 (D-0.45, `services/shop_logo.py`). `logo_url` выше — исходник из сети;
    # наружу он не уходит. `logo_wide_key` — из него автоматически при снятии магазина (широкая
    # коробка, только экран магазина), `logo_wide_src` — из какого адреса сделан (сеть сменила
    # логотип → переделать). На карточке логотипа нет ни в каком виде (амендмент 2: строка бренда).
    logo_wide_key: Mapped[str | None] = mapped_column(String(500))
    logo_wide_src: Mapped[str | None] = mapped_column(String(500))
    # Города с офлайн-магазинами (D-0.28), правятся в CRM. Тот же канонический набор, что у
    # `User.city` / `Event.city`, иначе таргет по городу не сойдётся.
    cities: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, server_default=text("'{}'")
    )
    placement: Mapped[ShopPlacement] = mapped_column(
        Enum(ShopPlacement, name="shop_placement"),
        default=ShopPlacement.MAIN,
        server_default=ShopPlacement.MAIN.value,
        nullable=False,
    )
    # Рубильник из CRM. Env-выключатель (`SHOP_DISABLED_CONNECTORS`) — отдельный, сильнее этого.
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # D-0.48 (владелец 23.09): «магазин готов к появлению в ленте». Разрешение ОДНОРАЗОВОЕ и
    # необратимое — снять нельзя ни из CRM, ни ручкой (409 в `patch_store`), потому что к моменту
    # снятия товар уже может лежать у людей в сохранённом и в гардеробе, и исчезнувший магазин
    # оставил бы их с вещью-призраком.
    #
    # Три ручки видимости живут рядом и отвечают на разные вопросы:
    #   env `SHOP_DISABLED_CONNECTORS` — «этот коннектор вообще не трогать» (сильнее всех);
    #   `enabled` — «показывать ли ПРЯМО СЕЙЧАС» (обратимо, гасит каталог одним UPDATE);
    #   `ready_for_feed` — «можно ли показывать КОГДА-ЛИБО» (необратимо, ставит человек).
    ready_for_feed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    ready_for_feed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Модератор, открывший магазин (CRM-аудит, как `ShopCategoryMap.decided_by`).
    ready_for_feed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    # Прогон «обработать все фото» (D-0.48, `services/shop_media_backfill.py`): статус, курсор по
    # id карточек и когда трогали. Прогресс сюда НЕ пишется — его считает SQL по самим
    # `shop_products.pictures`, иначе счётчик и кадры разъедутся на первой же ошибке.
    media_backfill: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Снос производных данных нейронки по магазину (license 25.09 п. 4, `shop_features.
    # purge_store_derived`): порядок кадров, рамки и атрибуты этого магазина больше не
    # запрашиваются, пока флаг не снимут руками. Ставится по претензии сети или магазина.
    ai_processing_disabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Счётчики последнего снятия (08-ui-final §1.4): сколько пришло / upsert'нуто / пропало /
    # несматчено; по ним же предупреждение, если каталог упал на >50 %.
    last_sync_stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (UniqueConstraint("connector_key", name="uq_shop_stores_connector_key"),)


# D-0.48: необратимость `ready_for_feed` держит БАЗА, а не только сервис — мимо `patch_store`
# ходят psql и будущие скрипты. Триггер, а не CHECK: CHECK ограничивает значение, а запретить
# надо ПЕРЕХОД `true → false`.
#
# Вешается здесь, а не только в миграции, чтобы он был и там, где схему поднимает
# `Base.metadata.create_all` (тесты): иначе замок жил бы на проде и отсутствовал ровно там, где
# его проверяют.
# `DDL` в SQLAlchemy без аннотаций — отсюда ignore на обе конструкции.
_READY_ONE_WAY_FN = DDL(  # type: ignore[no-untyped-call]
    """
CREATE OR REPLACE FUNCTION shop_store_ready_is_one_way() RETURNS trigger AS $$
BEGIN
    IF OLD.ready_for_feed AND NOT NEW.ready_for_feed THEN
        -- Без плейсхолдеров в тексте: строка едет через SQLAlchemy DDL, и одиночный процент
        -- она принимает за подстановку параметра.
        RAISE EXCEPTION 'shop_stores.ready_for_feed is one-way, store cannot be unpublished'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""
)
_READY_ONE_WAY_TRIGGER = DDL(  # type: ignore[no-untyped-call]
    "CREATE TRIGGER shop_store_ready_one_way BEFORE UPDATE ON shop_stores "
    "FOR EACH ROW EXECUTE FUNCTION shop_store_ready_is_one_way()"
)
event.listen(ShopStore.__table__, "after_create", _READY_ONE_WAY_FN)
event.listen(ShopStore.__table__, "after_create", _READY_ONE_WAY_TRIGGER)


class ShopFrameBatch(Base, IdCreatedMixin):
    """Партия запросов к нейронке на порядок кадров (D-0.46): одна строка на batch Anthropic.
    `items` — снимок того, что ушло: `{custom_id: {product_id, srcs}}`; результат применяется,
    только если `srcs` у позиции те же, что были при отправке (снятие фида могло их сменить)."""

    __tablename__ = "shop_frame_batches"

    batch_id: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    # in_progress → ended (результаты применены) | abandoned (не завершилась в срок).
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="in_progress")
    items: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # Итог применения: `{applied, kept, discarded, errored, expired, invalid}` и токены.
    counts: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("batch_id", name="uq_shop_frame_batches_batch_id"),)


class ShopProduct(Base, IdCreatedMixin):
    """Карточка = модель × цвет (D-0.34): у Finn Flare `group_id` + цвет, у Zarina база артикула.
    Размеры — в `ShopSku`, если магазин их отдаёт (`has_sizes`)."""

    __tablename__ = "shop_products"

    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="CASCADE"), nullable=False
    )
    # Стабильный ключ карточки внутри магазина; по нему upsert при каждом снятии.
    external_key: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    vendor: Mapped[str | None] = mapped_column(String(120))
    # Описание товара с экрана товара. NULL у большинства магазинов: `<description>` в фидах либо
    # пусто (Finn Flare, Ostin), либо одна рекламная болванка на весь каталог (Zarina) — решает
    # коннектор (`description_of`). Настоящее описание отдаёт только Love Republic.
    description: Mapped[str | None] = mapped_column(String(2000))
    # Поиск по словам (02.10.2026, `docs/research/shop-search-2026-10-02/04-architecture.md`):
    # генерируемая колонка, Postgres пересчитывает её сам при записи `title`/`description`, так
    # что второго писателя и рассинхрона с текстом нет. Название весом A, описание B. `attrs` в
    # выражение не входит: `attrs->>'name'` пуст у всех магазинов, а цвет и материал уходят в
    # оси `shop_product_features`. На запросе читается только для остатка слов, которые парсер
    # (`shop_search`) не разложил по осям; GIN ниже отвечает за `@@`.
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('russian', coalesce(title, '')), 'A') || "
            "setweight(to_tsvector('russian', coalesce(description, '')), 'B')",
            persisted=True,
        ),
        nullable=True,
    )
    # Наш атомик (`categories.key`, D-44). NULL, пока узел фида не смаплен (→ status UNMAPPED).
    # SET NULL, а не CASCADE: снятие категории не должно уносить каталог магазина.
    category_key: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("categories.key", ondelete="SET NULL")
    )
    # Узел фида, из которого пришла карточка — ключ в `shop_category_map` и след для CRM.
    external_category_id: Mapped[str | None] = mapped_column(String(60))
    external_category_path: Mapped[str | None] = mapped_column(String(500))
    # Атомик карточки определён СЛОВОМ НАЗВАНИЯ, а не узлом фида (19-feed-mapping §3.4: у Zarina
    # это основной способ). Решение модератора по узлу такие карточки не переклеивает — иначе
    # куртка из узла с юбками стала бы юбкой (QA 21.09, дефект 2).
    category_from_title: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Почему карточка погашена (`excluded_word:носки`, `excluded_node:…`, `ignored_node`,
    # `bad_out_url_scheme`) — пишет снятие фида. NULL у живой карточки. Нужна, чтобы CRM
    # (включение магазина, решение по узлу) не оживляла то, что коннектор выбросил по D-0.35.
    exclusion_reason: Mapped[str | None] = mapped_column(String(120))
    # Рубли целиком. `old_price` — как пришёл из фида; ни на экран (D-0.25: только финальная
    # цена), ни в скор и фильтры ленты он не идёт (владелец 25.09: на скидки магазина не смотрим).
    # Чип «Дешевле на N ₽» у сохранённого считается от цены на момент сохранения, не отсюда.
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    old_price: Mapped[int | None] = mapped_column(Integer)
    # Картинки в порядке фида. Элемент — либо `str` (оригинал по ссылке CDN магазина, ещё не
    # обработан), либо `{src, preview_key, band_key, blurhash, w, h}` после воркера `shop_media`
    # (превью + пред-размытая полоса D-0.20 в нашем S3, ключи `shop/…`, идемпотентно по `src`).
    # Разбор обоих видов — `shop_sync_service.picture_src`.
    pictures: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    # Ключ полосы ПЕРВОЙ обработанной картинки — карточке в ленте нужна одна.
    picture_blur: Mapped[str | None] = mapped_column(String(500))
    # Порядок кадров от нейронки (D-0.46, `services/shop_frames.py`): `{v, model, at, batch_id,
    # order: [src…] лучший первым, confidence, frames: {src: {view, item_visible, item_fit,
    # tryon_fit, packshot_fit, other_items}}, usage}`. `pictures` выше ВСЕГДА в порядке магазина;
    # перестановка применяется при чтении (`shop_frames.ordered_pictures`) и только пока набор
    # `src` совпадает с `order` — магазин сменил фото, и она гаснет сама. Неудача хранится тут же:
    # `{v, srcs, error, attempts}` — чтобы не перепрогонять кривую позицию каждый час.
    frame_analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # `color`, `color_rgb`, `materials[]`, `season`, `branch` women|kids (19-feed-mapping §4).
    attrs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # False у магазинов без размеров в фиде (Zarina): на экране «Размеры на сайте магазина».
    has_sizes: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # D-0.49 (фаза C, 21-feed-personalisation §3а.2): коды `ItemSize` тех SKU, что в наличии
    # (`stock > 0` или остаток неизвестен). Материализовано из `shop_skus`, пересчитывается в
    # `_sync_skus` при каждом снятии карточки. NULL — ни одного распознанного размера в наличии
    # (магазин без размеров, всё распродано, метки не распознаны). Ради этой колонки фильтр «Мой
    # размер» и слагаемое размера в скоре читают ОДИН массив через `&&` вместо коррелированного
    # `EXISTS (SELECT … FROM shop_skus)` на каждую строку каталога — ровно то, что уводило ленту в
    # seq scan по 10⁵ карточек (там и решалось: снапшот колоды или колонки — выбраны колонки).
    sizes_in_stock: Mapped[list[str] | None] = mapped_column(ARRAY(String(24)))
    # Партнёрская ссылка с плейсхолдером subid; подстановка — в `POST /shop/products/{id}/out`.
    out_url: Mapped[str] = mapped_column(String(2000), nullable=False)
    # Прямой URL страницы товара на сайте магазина (без партнёрской обёртки), для сверки.
    destination_url: Mapped[str | None] = mapped_column(String(2000))
    # Токен ОРД для строки «Реклама · <рекламодатель> · erid <…>» (D-0.31); NULL → erid магазина.
    erid: Mapped[str | None] = mapped_column(String(60))
    # Наличие по данным фида (в отличие от `status`, который считает и наши правила).
    available: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    status: Mapped[ShopProductStatus] = mapped_column(
        Enum(ShopProductStatus, name="shop_product_status"),
        default=ShopProductStatus.UNMAPPED,
        server_default=ShopProductStatus.UNMAPPED.value,
        nullable=False,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Обновляется каждым снятием, где карточка есть; `missing_streak` растёт, когда нет.
    # Два пропуска подряд → SOLD_OUT (19-feed-mapping §5).
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    missing_streak: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # sha256 нормализованной карточки: снятие фида пропускает UPDATE, если хэш не изменился
    # (идемпотентность upsert'а без сравнения полей).
    content_hash: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("store_id", "external_key", name="uq_shop_product_store_external"),
        # Колода ленты и админский список: активные карточки магазина (08-ui-final §1.2).
        Index("ix_shop_products_store_status", "store_id", "status"),
        # Вкус по атомику — тот же сигнал, что у Даром; фильтр «категория».
        Index("ix_shop_products_category_key", "category_key"),
        # Снятие фида: «кого не было в последнем снятии» и переход в SOLD_OUT.
        Index("ix_shop_products_last_seen_at", "last_seen_at"),
        # Фильтр «Мой размер»: `sizes_in_stock && ARRAY[…]` (D-0.49). GIN — единственный тип
        # индекса, который отвечает на пересечение массивов; B-tree по массиву тут бесполезен.
        Index("ix_shop_products_sizes_in_stock", "sizes_in_stock", postgresql_using="gin"),
        # Остаток слов запроса: `search_tsv @@ to_tsquery('russian', …)`. `fastupdate = off`: записи
        # идут пачками ночью, а pending list по умолчанию сканируется на каждом запросе линейно.
        Index(
            "ix_shop_products_search_tsv",
            "search_tsv",
            postgresql_using="gin",
            postgresql_with={"fastupdate": "off"},
        ),
    )


class ShopSku(Base, IdCreatedMixin):
    """Размер внутри карточки (есть у Finn Flare, нет у Zarina)."""

    __tablename__ = "shop_skus"

    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="CASCADE"), nullable=False
    )
    # offer id в фиде (Finn Flare: одна строка YML на размер).
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    # Метка как в фиде («XS», «44», «One Size») — показывается, если `size` не распознан.
    size_label: Mapped[str] = mapped_column(String(40), nullable=False)
    # Наша шкала (D-52), через таблицу соответствия коннектора; NULL = метка не распознана.
    # Фильтр «Есть мой размер» работает по этой колонке. Тип `item_size` общий с `items.size`.
    size: Mapped[ItemSize | None] = mapped_column(Enum(ItemSize, name="item_size"))
    # Остаток по фиду; NULL = сеть не отдаёт.
    stock: Mapped[int | None] = mapped_column(Integer)
    # Рубли; NULL = цена карточки.
    price: Mapped[int | None] = mapped_column(Integer)
    # Ссылка на конкретный размер у магазина (с плейсхолдером subid); NULL = ссылка карточки.
    out_url: Mapped[str | None] = mapped_column(String(2000))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("product_id", "external_id", name="uq_shop_sku_product_external"),
    )


class ShopCategoryMap(Base, IdCreatedMixin):
    """Соответствие узла фида нашему атомику, по магазину (19-feed-mapping §3). Узел без записи
    получает PENDING и попадает в очередь CRM; решение принимается один раз, дальше автоматом."""

    __tablename__ = "shop_category_map"

    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="CASCADE"), nullable=False
    )
    external_category_id: Mapped[str] = mapped_column(String(60), nullable=False)
    # Путь узла в дереве фида («Женщинам / Одежда / Джинсы») — модератору, чтобы решать.
    external_path: Mapped[str | None] = mapped_column(String(500))
    category_key: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("categories.key", ondelete="SET NULL")
    )
    status: Mapped[ShopCategoryMapStatus] = mapped_column(
        Enum(ShopCategoryMapStatus, name="shop_category_map_status"),
        default=ShopCategoryMapStatus.PENDING,
        server_default=ShopCategoryMapStatus.PENDING.value,
        nullable=False,
    )
    # Модератор, принявший ручное решение (CRM-аудит, как `Event.created_by`); NULL у AUTO.
    decided_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "store_id", "external_category_id", name="uq_shop_category_map_store_external"
        ),
    )


class ShopFavorite(Base, IdCreatedMixin):
    """Сохранённый товар — свайп вправо в Shop (D-0.21). Бесплатно, без корешка, без холда;
    +1 на счётчик сердца в баре, пока `seen_at` пуст. Экран «Избранное» склеивает эти строки с
    `favorites` по `created_at`."""

    __tablename__ = "shop_favorites"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Цена на момент сохранения (рубли). Снятие фида её НЕ трогает — разница с текущей даёт чип
    # «Дешевле на N ₽» (19-feed-mapping §5 п.2).
    saved_price: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL = ещё не просмотрено во вкладке → считается в счётчик на сердце; `POST /favorites/seen`
    # проставляет всем разом.
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Сердце поставила система, а не она: «Сегодня» кладёт вещь в Шкаф (m21, гейт 26.10). Видно в
    # «Из магазинов», а вкус, ценовой коридор, пуши вкуса и популярность на нём не учатся. Её
    # собственное сердце на ту же вещь снимает признак (`shop_service.favorite_add`).
    by_system: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )

    __table_args__ = (
        # Одно сохранение на (user, product); повтор идемпотентен (ON CONFLICT DO NOTHING).
        UniqueConstraint("user_id", "product_id", name="uq_shop_favorite_user_product"),
        # Список «Избранное» по времени сохранения + счётчик непросмотренного.
        Index("ix_shop_favorites_user_created", "user_id", "created_at"),
    )


class ShopSwipeLeft(Base, IdCreatedMixin):
    """Скрытый товар — свайп влево в Shop: не показывать 7 дней (D-0.9), потом карточка может
    вернуться. В отличие от `swipe_lefts` у вещей (навсегда), здесь срок — `until`."""

    __tablename__ = "shop_swipes_left"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # До какого момента карточка скрыта; повторный свайп сдвигает срок (upsert по uq).
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # M14: скип сделан под активным фильтром ленты (категория, размер, цена). Такой отказ говорит
    # «не это из отобранного», а не «не люблю эту категорию», и во вкус идёт с весом
    # `taste_filtered_skip_w`. NULL — клиент не сообщил (старые линии): полный вес.
    filtered: Mapped[bool | None] = mapped_column(Boolean)
    # SWAP 2.0 (04 §3): `scroll` — пролистнула (скрытие 3 дня), `dismiss` — крестик (7 дней).
    # NULL — старый клиент = свайп колоды.
    gesture: Mapped[str | None] = mapped_column(String(12))

    __table_args__ = (
        UniqueConstraint("user_id", "product_id", name="uq_shop_swipe_left_user_product"),
        # Колода: «минус скрытые, у которых until > now()».
        Index("ix_shop_swipes_left_user_until", "user_id", "until"),
    )


def coarse_hour(at: datetime | None = None) -> datetime:
    """Час UTC — точность `shop_out_clicks.created_at` (D-183, security 12.10).

    Середина часа (HH:30), а не начало: у намерений время — начало суток (`coarse_day`), и клик
    нулевого часа с началом часа совпал бы с ними до микросекунды — равенство времён снова стало
    бы ключом джойна клик ↔ человек (security 24.09, M-1). Сутки и по UTC, и по МСК (+3 целых
    часа) середина часа не меняет: сверка с кабинетом по дням сходится как прежде."""
    now = at or datetime.now(UTC)
    return now.astimezone(UTC).replace(minute=30, second=0, microsecond=0)


class ShopOutClick(Base, IdCreatedMixin):
    """Уход к магазину (`POST /shop/products/{id}/out`) — для метрики и сверки с кабинетом сети.

    Append-only и БЕЗ FK на `users`: сюда пишется только `subid` — партнёрская метка, та же, что
    подставлена в ссылку. `user_id` и телефон в партнёрскую цепочку не уходят (08-ui-final §0), а
    значит и здесь их нет — сверка с кабинетом идёт по subid.
    FK на товар/SKU — SET NULL: журнал переживает чистку каталога, счётчики по дням остаются.

    D-183 (security 12.10): с привязкой событий к человеку журнал — единственное место, где живёт
    уход в магазин, и сводиться с соседними журналами он не должен. Поэтому: `subid` — отдельный
    псевдоним (`analytics.subid`, ключ `SUBID_KEY`), а не хэш сессии; `created_at` огрублён до
    часа (`coarse_hour`), а `id` случайный (`shop_out_intent.random_id`) — ни время, ни порядок id
    не выстраивают клики против строк человека. Сверке с кабинетом Admitad хватает дня.
    """

    __tablename__ = "shop_out_clicks"

    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL"), index=True
    )
    sku_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_skus.id", ondelete="SET NULL")
    )
    # Партнёрская метка (`analytics.subid`: HMAC по `SUBID_KEY`, без ключа — хэш сессии), не
    # идентификатор человека. NULL после ретенции (12 мес, security 21.09 M-4): строка остаётся
    # для сверки, псевдоним нет.
    subid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # SWAP 2.0 (волна 0, m1): откуда ушла — лента, образ, «Не хватает», Нить… Мостик в партнёрку
    # по поверхностям (KPI 05 §7). Без `look_id`: образ знает человека, и клик снова сводился бы
    # с ним — ровно то, что D-183 здесь закрыл.
    surface: Mapped[str | None] = mapped_column(String(16))
    # Волна 2 (w2-m1): уход с ε-показа или с ранжированного — иначе уходы не делятся на ε в
    # отношении «ранжирование против случайного». Человека не раскрывает.
    explore: Mapped[bool | None] = mapped_column(Boolean)

    __table_args__ = (
        # Сверка с кабинетом сети идёт по дням.
        Index("ix_shop_out_clicks_created_at", "created_at"),
    )
