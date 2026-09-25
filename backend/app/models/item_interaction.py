"""ItemInteraction — пер-юзерный лог решений деки (feed-signals.md §3.1/§12.1, труба C).

Сырьё вкусового профиля. «Показ = решение» (§12.1): с удаления undo активная карточка покидает
деку только свайпом, поэтому строка на успешный ack свайпа И ЕСТЬ лог показов — отдельной
таблицы показов нет. INSERT — всем (D-127: основание договорное, opt-in снят) и при
включённом мастер-флаге сбора (`feed_signals_enabled`, §6).

Решения схемы (§3.1):
- `user_id` CASCADE — ⚠️ на удаление аккаунта НЕ срабатывает и никогда не срабатывал: удаление
  у нас МЯГКОЕ (`account_service` ставит `deleted_at`, строка `users` остаётся), а CASCADE ждёт
  физического DELETE. Прежняя редакция этой строки обещала «удаление аккаунта = удаление сырья
  (legal §6)» — обещание было ложным, и сырьё ушедших жило бессрочно (гейт-прогон 2026-08-30).
  Реально сырьё уносит `retention.purge_deleted_user_signals` через тот же grace, что и телефон;
  CASCADE остаётся страховкой на случай физического удаления строки юзера;
- `item_id` SET NULL — ретайр вещи не стирает вкусовой факт (паттерн WardrobeItem.item_id);
- `category_key`/`group_key` — СНИМОК строкой, не FK: атомики ретайрятся (D-71), исторический
  факт должен пережить ключ;
- БЕЗ unique (user_id, item_id): вещь легитимно возвращается через «Пропущенные» (D-31) и
  получает второе настоящее решение; идемпотентность ретраев — на уровне HTTP-вызова
  (interaction_id + Valkey SET NX EX 48h, см. feed_signal_service);
- `zoomed=true` при dwell_ms≈0 и нуле photo_views — кандидат на исключение из калибровки
  (тап-бот, §4.5); отдельной колонки-метки нет, признак выводится из хранимых полей.

Ретеншн (§3.3/§12.1): строка живёт 90 дней (у ушедшего аккаунта — до конца grace, см. выше);
позиционные колонки (`position`/`session_seq` и deck-пара `explore`/`deck_position`, а с волны C
и весь серверный лог выдачи — см. `POSITION_COLUMNS`) NULL-яются через 14 (legal). BRIN по
created_at — это будущая крупнейшая таблица проекта (@10k DAU — 0.45–1.2 млн строк/день,
§12.1), btree на ней стоил бы дороже самих строк.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import InteractionOutcome


class ItemInteraction(Base, IdCreatedMixin):
    __tablename__ = "item_interactions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="SET NULL"), index=True
    )
    category_key: Mapped[str] = mapped_column(String(40), nullable=False)
    group_key: Mapped[str] = mapped_column(String(40), nullable=False)
    outcome: Mapped[InteractionOutcome] = mapped_column(
        Enum(InteractionOutcome, name="interaction_outcome"), nullable=False
    )
    # Телеметрия внимания (§2) — всё опционально: старый APK шлёт голый item_id, и это норма.
    dwell_ms: Mapped[int | None] = mapped_column(Integer)
    photo_views: Mapped[int | None] = mapped_column(SmallInteger)
    zoomed: Mapped[bool | None] = mapped_column(Boolean)
    # §12.1: позиция карточки ВНУТРИ своей страницы GET /feed (не сквозной cursor — страницы
    # неоднородны из-за ε-подмеса) + сквозной номер карточки в сессии (бакеты усталости COEC).
    position: Mapped[int | None] = mapped_column(SmallInteger)
    session_seq: Mapped[int | None] = mapped_column(SmallInteger)
    # Deck-колонки (feed-deck-spec.md §12) — их ЗАПОЛНЯЕТ персональная колода (волна 2), запись
    # свайпа их не трогает (NULL в legacy-режиме): explore = показ из принудительного ε-пина
    # (исключать из оценки сортировки), deck_position — позиция в колоде на момент свайпа
    # (проставляет СЕРВЕР одним LPOS при ack).
    explore: Mapped[bool | None] = mapped_column(Boolean)
    deck_position: Mapped[int | None] = mapped_column(SmallInteger)
    # Внимание (Ф2, владелец 25.09): открывала ли второй экран карточки (описание) до решения.
    # NULL — клиент поля не прислал (старые линии OTA), это не «нет».
    info_opened: Mapped[bool | None] = mapped_column(Boolean)
    # Серверный лог выдачи (Ф1, `services/feed_log`): проставляет СЕРВЕР при записи решения из
    # меты отданной страницы, клиент ничего не шлёт. page_seq — номер страницы колоды (L(k)),
    # explore_propensity — вероятность ε-пина (IPS), lane — линия профиля по вещи, variant —
    # плечо холдаута, policy_version — какая формула отдала страницу, client_version — версия
    # приложения, cold_start_variant — сборка первой страницы новичка. Все — технические поля
    # Цели 13: NULL-яются ретеншном позиций через 14 дней вместе с position/deck_position.
    page_seq: Mapped[int | None] = mapped_column(SmallInteger)
    explore_propensity: Mapped[float | None] = mapped_column(Float)
    lane: Mapped[str | None] = mapped_column(String(16))
    variant: Mapped[str | None] = mapped_column(String(8))
    policy_version: Mapped[str | None] = mapped_column(String(24))
    client_version: Mapped[str | None] = mapped_column(String(20))
    cold_start_variant: Mapped[str | None] = mapped_column(String(16))
    # План ленты 25.09 (Ф3): семья цвета вещи СНИМКОМ на момент решения — одна из 16 семей
    # `moderation._COLORS_PRIMARY` (тот же словарь у Shop, `shop_color_map.FAMILIES`). Снимок, а не
    # джойн на item_features: перемодерация перезаписывает признаки, а решение принималось по
    # тому цвету, что был. NULL — у вещи нет цвета с уверенностью ≥ 0,5 (игрушка, книга, мусор,
    # неуверенная модель) или строка до Ф3. Атрибут вещи, не человека; живёт 90 дней со строкой.
    color_family: Mapped[str | None] = mapped_column(String(20))

    __table_args__ = (
        # Агрегация вкуса читает по юзеру и времени (§3.2); отдельный btree по user_id не нужен —
        # композит его покрывает.
        Index("ix_item_interactions_user_created", "user_id", "created_at"),
        # Ретеншн-воркер сканирует по времени; BRIN — потому что created_at монотонен, а таблица
        # append-only и станет крупнейшей (§12.1, флаг BA архитектору).
        Index("ix_item_interactions_created_brin", "created_at", postgresql_using="brin"),
    )


#: Технические поля строки, которые живут 14 дней, а не 90 (legal, Цель 13): позиция, ε и весь
#: серверный лог выдачи. Один список на ретеншн (`workers/feed_signals.null_stale_positions`) и
#: на тесты, чтобы новая колонка не пережила срок молча.
POSITION_COLUMNS: tuple[str, ...] = (
    "position",
    "session_seq",
    "explore",
    "deck_position",
    "page_seq",
    "explore_propensity",
    "lane",
    "variant",
    "policy_version",
    "client_version",
    "cold_start_variant",
)
