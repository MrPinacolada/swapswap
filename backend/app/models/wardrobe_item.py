"""WardrobeItem — a garment in a user's personal wardrobe (D-66). NOT an Item (a feed publication
with moderation / price / giveaway-status machine) and NOT a Favorite (a «хочу забрать» wishlist).
1:1 with User via user_id, no parent «Wardrobe» row (same shape as Favorite).

The photo is a SNAPSHOT copied into a private wardrobe/ key at add-time (original_photo_key), never
a live ref to Item.photos — so the wardrobe survives the source item leaving the feed / the D-15
photo purge / a hard-deleted Item (item_id → SET NULL).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import (
    BgStatus,
    WardrobeDisplayMode,
    WardrobeReviewDecision,
    WardrobeSourceType,
    WardrobeWarmth,
)


class WardrobeItem(Base, IdCreatedMixin):
    __tablename__ = "wardrobe_items"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_type: Mapped[WardrobeSourceType] = mapped_column(
        Enum(WardrobeSourceType, name="wardrobe_source_type"), nullable=False
    )
    # Provenance ref (FEED_ITEM only). SET NULL — a hard-deleted Item must not cascade-kill the
    # wardrobe entry; the snapshot photo/title live on independently.
    item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="SET NULL"), index=True
    )
    # Provenance ref (SHOP_PRODUCT only): товар магазина-партнёра, из которого сняли кадр.
    # SET NULL по тому же доводу, что у `item_id`, и он здесь даже сильнее: каталог чужой, карточку
    # уносит снятие фида (или выключённый магазин через CASCADE от `shop_stores`), а вещь в шкафу
    # человека от этого пропасть не должна. Снимок фото, названия и категории живёт независимо —
    # гаснет только кнопка «в магазин».
    shop_product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL"), index=True
    )
    # SNAPSHOT — copied into a private wardrobe/ key at add-time (NOT a live Item.photos ref).
    original_photo_key: Mapped[str] = mapped_column(String, nullable=False)
    # bg-removal result (PNG w/ alpha), NULL until the worker finishes.
    cutout_photo_key: Mapped[str | None] = mapped_column(String)
    bg_status: Mapped[BgStatus] = mapped_column(
        Enum(BgStatus, name="wardrobe_bg_status"), default=BgStatus.PENDING, nullable=False
    )
    bg_retry_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # D-136: платный пэкшот fashn отработал на этой вещи (кредит списан). NULL — «не знаем»: всё,
    # что заведено до 2026-09-07, и всё, что обработано при выключенном пэкшоте. Признак нужен
    # именно на строке, а не в аналитике: поток `analytics_events` анонимен (user_id в нём нет by
    # design, D-60), поэтому «на кого потрачены кредиты» из него не достаётся в принципе. Тот же
    # приём, что `looks.rendered_on_preset` в D-135 — писать факт в момент события, а не выводить
    # его задним числом из текущего состояния флагов.
    bg_packshot: Mapped[bool | None] = mapped_column(Boolean)
    # 22.09: кадр товара, уехавший в шкаф, УЖЕ был пэкшотом (`shop_frames.wardrobe_frame` нашла
    # `packshot_fit >= WARDROBE_PACKSHOT_MIN`). Читает воркер вырезки: за перерисовку товарного
    # кадра в товарный кадр платить fashn не за что, а за кадр НА МОДЕЛИ — ровно за то же, за что
    # и на своей вещи (вешалка, комната, вещь не выпрямлена).
    #
    # Поле, а не повторный вызов `wardrobe_frame` по `shop_product_id`: карточка живая, магазин
    # меняет фото, нейронка переразмечает — и второй вызов ответил бы про ДРУГОЙ кадр, а в шкафу
    # лежит снимок, снятый один раз. Факт пишется в момент выбора (тот же приём, что `bg_packshot`
    # выше и `looks.rendered_on_preset` в D-135).
    #
    # NULL — «не знаем»: вещи не из магазина и строки до 22.09. Воркер читает NULL как «не платить»
    # (поведение до правки): пропущенный пэкшот портит силуэт одной вещи, лишний — уходит деньгами
    # по всему чужому ассортименту.
    shop_frame_packshot: Mapped[bool | None] = mapped_column(Boolean)
    # 23.09: снимок кадра товара СРЕЗАН до рамки вещи от нейронки (D-0.46, `frame.box`) перед
    # тем, как лечь в `original_photo_key`. Пэкшот и примерка видят вещь, а не весь образ на
    # модели. Тот же довод, что у `shop_frame_packshot`: факт пишется в момент выбора, живая
    # карточка потом меняется. Читает аналитика вырезки (доля провалов и откатов у срезанных
    # кадров против целых — по ней и судим, помогают ли рамки). NULL — не из магазина или
    # строка до 23.09; False — из магазина, рамки не было или она накрывала весь кадр.
    shop_frame_cropped: Mapped[bool | None] = mapped_column(Boolean)
    display_mode: Mapped[WardrobeDisplayMode] = mapped_column(
        Enum(WardrobeDisplayMode, name="wardrobe_display_mode"),
        default=WardrobeDisplayMode.AUTO,
        nullable=False,
    )
    # Type-group key (Category.group_key) for look-slotting + the TRYON_FIT_GROUPS gate. FEED_ITEM
    # inherits it from the source Category; OWN gets it from the 4-bucket mini-tag / auto-detect
    # (D-67).
    group_key: Mapped[str | None] = mapped_column(String(32))
    # B-77: снимок АТОМАРНОЙ категории источника (Category.key, напр. BOTTOMS_SHORTS) — строкой,
    # не FK (атомики ретайрятся, D-71). До этого атомик молча выбрасывался при импорте из ленты,
    # и погодный скоринг не мог отличить шорты от джинсов (обе — group_key=BOTTOMS): «в этом
    # норм» для юбки при +8. NULL — вещь OWN-флоу (детект атомиков не даёт) либо заведена до
    # B-77; для них штраф открытости не считается — честно, не угадываем.
    category_key: Mapped[str | None] = mapped_column(String(40))
    # D-94: юзерская «полка» ПОВЕРХ тонкой группы — group_key не трогаем (примерка живёт на нём).
    # SET NULL: удаление категории (будущее) не убивает вещь, она падает обратно в бакет.
    custom_category_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("wardrobe_custom_categories.id", ondelete="SET NULL"),
        index=True,
    )
    # D-118: утепление вещи (LIGHT/MID/WARM) — второй уровень атрибутов, на нём стоит погодный
    # подбор. NULL — тепло неизвестно: вещь заведена до D-118 либо распознавание промолчало. Это
    # не дырка, а рабочее значение: такая вещь считается по кривой ГРУППЫ, ровно как раньше
    # (`weather_score._warmth_delta` → 0), поэтому выкат не требует бэкфилла.
    warmth: Mapped[WardrobeWarmth | None] = mapped_column(
        Enum(WardrobeWarmth, name="wardrobe_warmth")
    )
    # §12.2 (feed-signals.md, миграция b7e1c4d2f905): девять визуальных осей вещи. OWN — эхо
    # детекта с клиента, перевалидированное `parse_visual_attrs` на записи (недоверенный вход);
    # FEED_ITEM — снапшот item.moderation_meta['visual_attrs'] на импорте. NULL — блока нет
    # (вещь до §12.2 / модель промолчала); пустой dict НЕ пишем — «{} vs не спрашивали» это
    # разные события, различать их обязана запись (прецедент — audit_meta модерации).
    visual_attrs: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # FEED_ITEM → snapshot of Item.title; OWN → user input or auto-detect (D-67, fill-if-empty).
    title: Mapped[str | None] = mapped_column(String(120))
    # D-95: ручной порядок внутри шкафа (drag в открытом виде). NULL = не переставлялась —
    # такие идут ПЕРВЫМИ по новизне (свежая вещь всплывает наверх даже в упорядоченном шкафу).
    sort_order: Mapped[int | None] = mapped_column(Integer)
    # D-137 (разбор, §5/§7 FR-5): когда про вещь в последний раз приняли решение и какое. Пара
    # колонок, а не одна дата «показать после»: срок считается ПРЕДИКАТОМ от настройки, поэтому
    # смена `wardrobe_review_keep_days` применяется сразу ко всему шкафу и без бэкфилла.
    #
    # Живут на СЕРВЕРЕ, а не в AsyncStorage, по трём причинам (BA FR-5): шкаф переживает
    # переустановку и смену устройства (тот же довод, что у `EventSeen`), решение — это состояние
    # ВЕЩИ, а не телефона, и знаменатель разбора из клиентского потока не собирается в принципе
    # (`user_id` в props аналитики запрещён by design, D-60).
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_decision: Mapped[WardrobeReviewDecision | None] = mapped_column(
        Enum(WardrobeReviewDecision, name="wardrobe_review_decision")
    )
    # D-137 (FR-3): ЭТА вещь шкафа опубликована в ленту вот этим `Item`. Отдельная колонка, а не
    # `item_id`: та занята обратной ссылкой на чужую вещь-ИСТОЧНИК у FEED_ITEM, и одно поле на два
    # противоположных смысла («откуда пришла» / «куда уехала») развалилось бы на первом же импорте
    # своей же опубликованной вещи из ленты — такая пара строк штатна (см. §4 BA-гейта).
    #
    # SET NULL по той же причине, что у `item_id`: hard-delete публикации не должен уносить вещь
    # из шкафа — снимок фото и название живут независимо.
    published_item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        # Idempotent re-add of the same feed item: one row per (user, item) for FEED_ITEM. Partial —
        # OWN items (item_id NULL) are never constrained (a user may add many of their own things).
        Index(
            "uq_wardrobe_user_feed_item",
            "user_id",
            "item_id",
            unique=True,
            postgresql_where=text("source_type = 'FEED_ITEM'"),
        ),
        # Тот же приём для товара магазина: повторный тап «в гардероб» по той же карточке обязан
        # вернуть ту же строку, а не завести вторую. Партиал по `source_type` — иначе индекс ловил
        # бы и строки с NULL-ссылкой (SET NULL после ухода товара из каталога), и второй товар
        # того же человека, чья карточка тоже успела погаснуть, в него бы не влез.
        Index(
            "uq_wardrobe_user_shop_product",
            "user_id",
            "shop_product_id",
            unique=True,
            postgresql_where=text("source_type = 'SHOP_PRODUCT'"),
        ),
        # D-137 FR-3: одна публикация — одна вещь шкафа. Партиал (OWN + NOT NULL) не конфликтует с
        # юником выше: тот покрывает только FEED_ITEM, этот только OWN, и пересечься они не могут.
        # Повторная публикация после терминала ПЕРЕЗАПИСЫВАЕТ поле той же строки, поэтому
        # уникальность держится и на втором заходе.
        Index(
            "uq_wardrobe_published_item",
            "published_item_id",
            unique=True,
            postgresql_where=text("source_type = 'OWN' AND published_item_id IS NOT NULL"),
        ),
        # D-142. Здесь стоял `ix_wardrobe_items_user_reviewed` на (user_id, reviewed_at), и он был
        # МЁРТВЫМ: предикат колоды считался на питоне, по `reviewed_at` не фильтровал и не
        # сортировал ни один запрос, а платили за него на каждой отметке разбора. Теперь предикат
        # уехал в SQL (`review_deck`), но и там (user_id, reviewed_at) не помог бы: диапазона по
        # `reviewed_at` в нём нет вовсе — порог зависит от `review_decision`, то есть это дизъюнкция
        # трёх условий, а селективность дают `source_type` и `created_at`.
        Index(
            "ix_wardrobe_items_review_deck",
            "user_id",
            "created_at",
            postgresql_where=text("source_type = 'OWN'"),
        ),
        # Keyset-курсор списка (D-142). Три выражения ровно в том порядке, в котором сортирует
        # `_ORDER_KEY`, все по возрастанию. Без индекса Postgres берёт `ix_wardrobe_items_user_id`
        # и досортировывает — на шкафу в тысячи вещей это сорт на каждой странице.
        Index(
            "ix_wardrobe_items_user_order",
            "user_id",
            text("(sort_order IS NOT NULL)"),
            text("COALESCE(sort_order, 0)"),
            text("(-id)"),
        ),
    )
