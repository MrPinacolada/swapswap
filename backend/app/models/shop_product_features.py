"""Признаки товара Shop для ленты (план ленты 25.09, Ф3 «Представление вещи»).

Одна строка на карточку. Два источника в одной строке, и это намеренно:

- **фид** (`feed_*`, `price_band`) пишет ночное снятие (`shop_features.refresh_store_feed`):
  семья цвета по слову фида, пол детской вещи по сегменту фида (девочки / мальчики), ценовая
  полоса. Работает сразу, без платных вызовов — запасной путь цвета;
- **Sonnet** (оси атрибутов, `source = sonnet`) пишет сбор партии `shop_frames` по запросу
  a{pid}: те же девять осей, что у нейромодерации Даром (`moderation._ATTR_FIELDS`, один словарь
  на три ленты), плюс тепло, пол вещи и отдельная уверенность в цвете.

`source` говорит, чья разметка действует: `feed` — Sonnet ещё не отвечал (или его разметку
снесли, `purge_store_derived`), `sonnet` — ответ есть, и он ВСЕГДА вытесняет фид (цвет фида
тогда не читается вовсе, даже если Sonnet цвет не разглядел). Цвет фида при этом остаётся в
строке: сверка «Sonnet против фида» — диагностика точности, а не источник.

Валидность ответа Sonnet привязана к подписи НАБОРА кадров (`sig`, `shop_frames.srcs_signature`),
а не к кадру, ушедшему в запрос: перестановка кадров (p{pid}) атрибуты не гасит. Магазин сменил
фото — позиция снова кандидат, но старая разметка читается до нового ответа (вещь та же).

Попытки (`attempts`, `attempt_sig`) — как у перестановки: кривой ответ или ошибка партии
копятся на один набор кадров, после потолка позиция остаётся на фиде и бюджет не жжёт.

`store_id` продублирован (есть у `shop_products`) ради сноса по магазину одной командой
(license 25.09 п. 4) без джойна по каталогу.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

SOURCE_FEED = "feed"
SOURCE_SONNET = "sonnet"


class ShopProductFeatures(Base):
    __tablename__ = "shop_product_features"

    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="CASCADE"), primary_key=True
    )
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(8), nullable=False, default=SOURCE_FEED, server_default=SOURCE_FEED
    )
    # ── фид ──
    # Семья цвета по слову `attrs.color` (`shop_color_map.color_family`); NULL — слова нет или
    # оно неизвестно словарю.
    feed_color: Mapped[str | None] = mapped_column(String(16))
    # Пол детской вещи по сегменту фида: GIRL / BOY / UNISEX; NULL у взрослых и там, где фид
    # сегмента не даёт.
    feed_gender: Mapped[str | None] = mapped_column(String(8))
    # Ценовая полоса (`shop_features.price_band`): 0 — до 1 000 ₽ … 5 — от 10 000 ₽.
    price_band: Mapped[int | None] = mapped_column(SmallInteger)
    # ── текст магазина (поиск в ленте 02.10, `shop_attr_lexicon.text_axes`) ──
    # Оси по названию и описанию, теми же словарями, что разбирает запрос человека. Это слово
    # магазина, а не производная нейронки: `purge_store_derived` их не трогает, от `sig`/`version`
    # кадров они не зависят. Значения — коды осей Sonnet плюс `PRINT` («с принтом» без вида) и
    # `SOLID` («однотонный»). NULL — текст молчит. Фильтр и скор читают правило ПО ОСИ
    # (`shop_features.has_print_sql` и др.), не `source` строки.
    text_print: Mapped[str | None] = mapped_column(String(16))
    text_fit: Mapped[str | None] = mapped_column(String(16))
    text_silhouette: Mapped[str | None] = mapped_column(String(16))
    text_length: Mapped[str | None] = mapped_column(String(16))
    # ── Sonnet (a{pid}) ──
    color_primary: Mapped[str | None] = mapped_column(String(16))
    color_secondary: Mapped[str | None] = mapped_column(String(16))
    color_confidence: Mapped[float | None] = mapped_column(Float)
    print: Mapped[str | None] = mapped_column(String(16))
    fit: Mapped[str | None] = mapped_column(String(16))
    length: Mapped[str | None] = mapped_column(String(16))
    silhouette: Mapped[str | None] = mapped_column(String(16))
    material_look: Mapped[str | None] = mapped_column(String(16))
    style_tags: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)))
    warmth: Mapped[str | None] = mapped_column(String(8))
    # На кого рассчитана ВЕЩЬ (крой, цвет, название): GIRL / BOY / UNISEX / UNCLEAR. Не про
    # ребёнка-модель на фото (license 25.09 п. 2).
    kids_gender: Mapped[str | None] = mapped_column(String(8))
    attrs_confidence: Mapped[float | None] = mapped_column(Float)
    # Версия запроса (`shop_frames.ATTRS_VERSION`), подпись набора кадров и ключ кэша по
    # картинке, с которыми получен ответ.
    version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    sig: Mapped[str | None] = mapped_column(String(16))
    cache_key: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str | None] = mapped_column(String(80))
    batch_id: Mapped[str | None] = mapped_column(String(80))
    attrs_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Неудачи Sonnet на один набор кадров.
    attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    attempt_sig: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("source IN ('feed', 'sonnet')", name="ck_shop_product_features_source"),
        # Снос по магазину и покрытие по магазину на панели.
        Index("ix_shop_product_features_store", "store_id"),
        # Уборка кэша: «на эту запись ещё кто-то ссылается».
        Index("ix_shop_product_features_cache_key", "cache_key"),
    )


class ShopAttrCache(Base):
    """Кэш ответов a{pid} по картинке (план ленты 25.09): перевыпущенная карточка Ostin и дубли
    между магазинами получают разметку без повторной оплаты.

    Ключ — хэш байтов кадра + ключ категории: одну и ту же фотографию образа магазин может
    повесить и на свитер, и на джинсы, и «атрибуты названной вещи» у них разные. `store_ids` —
    все магазины, откуда пришла картинка (происхождение для сноса по магазину, license 25.09
    п. 4): снесли последний — запись удаляется."""

    __tablename__ = "shop_attr_cache"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Провалидированный ответ (`shop_frames.parse_attr_result`), без свободного текста.
    attrs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    store_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), nullable=False, server_default=text("'{}'")
    )
    model: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
