"""Item — a thing offered (MVP: GIVEAWAY only). Status machine:
PENDING → ACTIVE → RESERVED → HANDED_OVER / REJECTED.

condition + price_points are NULL until moderation runs, then snapshotted (D-02).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import ItemCondition, ItemSize, ItemStatus, ItemType


class Item(Base, IdCreatedMixin):
    __tablename__ = "items"

    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[ItemType] = mapped_column(
        Enum(ItemType, name="item_type"), default=ItemType.GIVEAWAY, nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), index=True, nullable=False
    )
    # condition + price are the EFFECTIVE (priced) values, set by moderation (NULL while PENDING).
    condition: Mapped[ItemCondition | None] = mapped_column(
        Enum(ItemCondition, name="item_condition")
    )
    # B-05: what the user claimed at upload (immutable). The neuro-sanitizer verifies it; on a
    # material overstatement (rank gap ≥2) the effective `condition` is downgraded to neuro's.
    declared_condition: Mapped[ItemCondition | None] = mapped_column(
        Enum(ItemCondition, name="item_condition")
    )
    # B-05: optional free-text «что стоит знать» about the condition (≤80), shown to the receiver.
    condition_note: Mapped[str | None] = mapped_column(String(80))
    # B-05: neuro-detected defect tags (stains/pilling/...), a descriptive axis (NOT a price input).
    defect_flags: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    price_points: Mapped[int | None] = mapped_column(Integer)
    # D-150 (владелец 2026-09-24): отдающий может СНИЗИТЬ цену своей вещи. `price_points` — итоговая
    # цена, её и только её читают сделки, лента и баллы (HOLD/CREDIT). Рядом:
    # `system_price_points` — цена по D-02 (категория × состояние), снимок модерации, в аналитике
    # остаётся «сколько вещь стоит по шкале»; `owner_price_points` — число, которое ввёл отдающий
    # (NULL — не снижал). Итог = min(system, owner) — `pricing.apply_prices`. Модерация
    # пересчитывает system и сохраняет выбор отдающего, если он всё ещё не выше новой шкалы.
    system_price_points: Mapped[int | None] = mapped_column(Integer)
    owner_price_points: Mapped[int | None] = mapped_column(Integer)
    # D-52: user-declared size (scale-namespaced, e.g. APPAREL_44), NULL for one-size categories or
    # when skipped. Purely descriptive/filterable — never neuro-inferred, does NOT touch price.
    size: Mapped[ItemSize | None] = mapped_column(Enum(ItemSize, name="item_size"))
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    # D-64 perf: blurhash-плейсхолдеры, выровнены по индексу с photos (элемент может быть NULL —
    # best-effort; NULL колонки = вещь залита до фичи). Пересчёт при resubmit вместе с photos.
    photo_blurhashes: Mapped[list[str | None] | None] = mapped_column(ARRAY(String))
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ItemStatus] = mapped_column(
        Enum(ItemStatus, name="item_status"),
        default=ItemStatus.PENDING,
        index=True,
        nullable=False,
    )
    rejected_reason: Mapped[str | None] = mapped_column(String(300))
    resubmit_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # Retention/analytics anchors (D-32/D-34), auto-stamped by the lifecycle listener:
    # activated_at = first ACTIVE (72h-liquidity clock); terminal_at = HANDED_OVER/REJECTED
    # (photo-purge clock, cleared on resubmit back to a non-terminal status).
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # L26 (аудит ленты 2026-09-25): КАЖДЫЙ вход в ACTIVE, включая повторный (отказ хозяйки,
    # таймаут заявки, ручное одобрение). `activated_at` ставится один раз и держит часы 72 ч,
    # поэтому вернувшаяся вещь в живую колоду не вливалась до пересборки.
    reactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M5 (аудит 2026-09-25): точка отсчёта толпы. Ручное одобрение модератором обнуляет
    # «мимо» и показы и ставит сюда время: ночной пересчёт и знаменатель решений считают только
    # то, что было ПОСЛЕ, иначе автоскрытие срабатывало снова через 5 минут на тех же данных.
    feed_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Geo (D-03): feed is filtered by district (current + 1 neighbor / city, B-46).
    district: Mapped[str | None] = mapped_column(String(120), index=True)
    # ⚠️ PRIVATE — the true pickup point. NEVER serialize lat/lon into any Read schema or
    # public response (B-55 gate): others only see the obfuscated circle (geo.obfuscate_point).
    # geo_pinned=false → coarse owner-inherited coords (legacy); true → a precise map pin
    # (152-ФЗ Цель 2б), purged N days after terminal (D-32).
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    # B-55: true when lat/lon is a user-set precise pin (vs coarse inherited) → the obfuscated
    # circle is shown for this item; also the audit flag for security review of geo submissions.
    geo_pinned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    moderation_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Номер ПРОХОДА модерации. Растёт на каждом входе вещи в PENDING; вердикт сверяет его под
    # локом и выбрасывается при расхождении.
    # Зачем: единственным признаком «это всё ещё мой предмет» был статус PENDING, а он не токен —
    # второй заход в него неотличим от первого. Две правки фото подряд дают две задачи; первая
    # возвращается с вердиктом по СТАРЫМ фото и применяет его к строке с новыми (цена, состояние,
    # качество кадра — всё от снимков, которых уже нет), а вторая молча выходит, потому что
    # статус уже не PENDING. Новые фото не проверял никто.
    # Секундного `pending_since` для этого мало: две правки в одну секунду дают одинаковый штамп.
    moderation_epoch: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # Записанное «намерение передать в благотворительность» (D-51). Сам off-ramp снят с продукта
    # 2026-08-03 (владелец: «убирать, если не юзаем») — предложение больше не показывается и не
    # ставится воркером, новых CHARITY_PENDING не появляется. Колонка остаётся ради уже
    # проставленных намерений: это след решения живого человека, стирать его нечем.
    charity_intent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Feed ranking Layer 2 (§3 C): 0..1 photo-presentation quality from the neuro pass — how well
    # the best shot showcases the item to a swiper (frame/focus/light/background), NOT the item's
    # condition (orthogonal axis). NULL until a Layer-2 vision pass sets it (old items → 0 term).
    presentation_quality: Mapped[float | None] = mapped_column(Float)
    # Feed ranking (docs/architecture/feed-algorithm.md, Layer 1). Denormalized signal counters
    # (source of truth = favorites/swipe_lefts/deals; incremented on the event, healed nightly) +
    # the materialized `feed_score` the worker recomputes (5-min cron). `feed_score` is a FLOAT
    # ranking heuristic, NOT money — the integer-only rule (#5) is about the ledger, not this.
    favorite_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    left_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Кумулятивный «мимо», уже унесённый ретеншном (D-32: `swipe_lefts` физически чистятся на
    # 7-й день — там `user_id`, окно стоит осознанно и не удлиняется). Без этой колонки числитель
    # штрафа обнулялся каждую неделю, а знаменатель `impressions` не режется НИЧЕМ и растёт вечно:
    # вещь, которую все листают мимо, со временем всплывала обратно наверх, а `autohide_rejected`
    # переставал срабатывать вовсе (прод: 3545 прогонов скоринга → 5 авто-скрытий). Строка с
    # `user_id` при этом не живёт ни секунды дольше — сюда переезжает только обезличенное ЧИСЛО.
    # Пишется РОВНО в одном месте — `retention.cleanup_swipe_lefts`, одним стейтментом с DELETE.
    # Стартует с нуля: удалённые до выката строки не восстановить, поэтому первые ~7 дней после
    # раскатки дробь всё ещё занижена — это ожидаемо и лечится временем, а не бэкфиллом.
    left_count_archived: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    request_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    impressions: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Труба A сигналов внимания (feed-signals.md §3): анонимный агрегат качества карточки —
    # Valkey-HINCRBY при свайпе → 5-мин flush (тот же паттерн, что impressions). Identity нет по
    # конструкции; вклад молодого И непроверенного аккаунта задемпфирован (×feed_favorite_young_
    # damp, §4.5). Вечные — умирают со строкой Item (§3.3). В feed_score в v1 НЕ подключены
    # (§0 п.4: сначала 2–4 недели чистого сбора, потом гейт data-scientist).
    dwell_ms_sum: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    dwell_samples: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    zoom_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    feed_score: Mapped[float] = mapped_column(
        Float, default=0.0, server_default="0", nullable=False
    )

    __table_args__ = (
        # Feed query: ACTIVE items in a district, newest first. Partial + (district, id desc)
        # lets Postgres MergeAppend the per-district index scans under LIMIT — scales to many
        # thousands of active items without a seq scan.
        Index(
            "ix_items_feed_active",
            "district",
            text("id DESC"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        # Ranked feed (D-feed Layer 1): ACTIVE items by score in a district. Kept ALONGSIDE the
        # chronological index (safe rollout behind the flag); drop the old one post-bake.
        Index(
            "ix_items_feed_score_active",
            "district",
            text("feed_score DESC"),
            text("id DESC"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
