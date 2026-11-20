"""Таблицы SWAP 2.0, волна 0 (docs/research/new-accent-2026-10-13/07-wave0-spec.md §1.2).

Одним модулем, потому что это фундамент одной волны: просмотры вертикальной ленты и дневная
сводка колоды (m1–m2), подписки и их платежи (m4), кэш цепочки рендера (m5), тред и память
стилиста Нити (m9), стиль-профиль (m10), маркер бесплатных грантов (m11).

Статусы и виды — `String` + CHECK (на маленьких таблицах), не PG-enum: волны 4–6 расширяют их
без `ALTER TYPE`. FK `CASCADE` / `SET NULL` здесь — страховка на физический purge: удаление
аккаунта мягкое (`account_service.delete_account`), настоящий каскад — явные `DELETE` там же.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Final

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy import text as sa_text  # `text` занято колонкой `StylistMessage.text`
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

# ── m1: просмотры вертикальной ленты (04-feed-vertical-signals.md §5) ─────────────────────────


class ShopView(Base, IdCreatedMixin):
    """Пролёты и повторные проходы по товару в вертикальной ленте: всё, что видно ≥ 80 %, но не
    дошло до решения. Движок ранжирования эту таблицу НЕ читает (иначе исключение в
    `compute_profile_pop` и рост чтения профиля под гейт задержки). Ретенция 90 / 14 дней.
    Удаление аккаунта чистит строки человека явно (security 19.10)."""

    __tablename__ = "shop_views"

    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="CASCADE"), nullable=False
    )
    session_seq: Mapped[int | None] = mapped_column(SmallInteger)
    visible_ms: Mapped[int | None] = mapped_column(Integer)
    gesture: Mapped[str | None] = mapped_column(String(12))
    returns: Mapped[int | None] = mapped_column(SmallInteger)
    ui: Mapped[str | None] = mapped_column(String(8))
    # Волна 2 (w2-m1): без них реплей через 3 недели не соберётся (гейт data-scientist 20.10) —
    # отношение к ε делится по ε-показам, страницам и входам, «почему» исключается, скорость жеста
    # — как у решения. Сюда же пишутся показы с плюсом без сердца («Примерить», «Похожие»,
    # шторка), но не сам уход в магазин (D-60).
    explore: Mapped[bool | None] = mapped_column(Boolean)
    page: Mapped[int | None] = mapped_column(SmallInteger)
    source: Mapped[str | None] = mapped_column(String(16))
    reason_kind: Mapped[str | None] = mapped_column(String(12))
    exit_v: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        Index("ix_shop_views_created", "created_at"),
        Index("ix_shop_views_user", "user_id"),
    )


#: Колонки просмотров, которые живут 14 дней (как `POSITION_COLUMNS` журнала решений).
SHOP_VIEW_POSITION_COLUMNS: tuple[str, ...] = ("session_seq", "explore", "page")


# ── m2: дневная сводка колоды без людей (решение 9, 04 §6–§7) ────────────────────────────────

#: Строка уходов в магазин: у `shop_out_clicks` нет позиции и ε, поэтому сентинелы в PK.
FEED_STATS_ALL: Final = "all"


class FeedDailyStat(Base):
    """База нынешней колоды для сравнения с вертикальной лентой после релиза. Без `user_id` по
    построению: ε и позиции в `shop_interactions` обнуляются через 14 дней, сводка их переживает.
    Отношение к ε по уходам недоступно (у `shop_out_clicks` нет признака ε) — принято."""

    __tablename__ = "feed_daily_stats"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    ui: Mapped[str] = mapped_column(String(8), primary_key=True)
    explore: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    depth_bucket: Mapped[str] = mapped_column(String(6), primary_key=True)
    page_seq: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    shows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    hearts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    skips: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    wardrobe: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    out_clicks: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    dwell_fast_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    dwell_ms_sum: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    exhausted_shows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    exhausted_shows_nofilter: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )


# ── m4: подписки (05-subscription.md v5.3; каркас, платёжная логика — волна 6) ───────────────

SUBSCRIPTION_PLANS: Final = ("basic", "pro")
SUBSCRIPTION_STATUSES: Final = ("pending", "active", "past_due", "cancelled", "expired")
#: Живая подписка — одна на человека (частичный уникальный индекс).
SUBSCRIPTION_LIVE_WHERE: Final = "status IN ('pending', 'active', 'past_due')"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Subscription(Base, IdCreatedMixin):
    """Каркас рекуррента волны 0. **Не используется:** в волне 6 рекуррента нет (касса на НПД,
    решение владельца 23.10), тариф берётся из `access_periods`. Таблица остаётся до выпила после
    релиза: миграции до волны 7 только добавочные.

    Подписка Basic / Pro. План человека — план живой строки, иначе `free` (строк у бесплатных
    нет). `payment_method_id` — токен рекуррента ЮKassa: ни в одной `*Out`-схеме и CRM-DTO, в
    логах только `external_id` (security 19.10)."""

    __tablename__ = "subscriptions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    plan: Mapped[str] = mapped_column(String(8), nullable=False)
    plan_next: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Ключ периода бюджетов: стабилен при апгрейде («бюджет Pro минус потраченное»).
    budget_period_key: Mapped[str | None] = mapped_column(String(10))
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(16))
    retry_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grace_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amount_kop: Mapped[int | None] = mapped_column(Integer)
    channel: Mapped[str | None] = mapped_column(String(8))
    provider: Mapped[str] = mapped_column(String(16), nullable=False, server_default="yookassa")
    payment_method_id: Mapped[str | None] = mapped_column(String(64))  # SECRET-ish: токен
    autopay_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    autopay_doc_hash: Mapped[str | None] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(_in("plan", SUBSCRIPTION_PLANS), name="ck_subscriptions_plan"),
        CheckConstraint(
            f"plan_next IS NULL OR {_in('plan_next', SUBSCRIPTION_PLANS)}",
            name="ck_subscriptions_plan_next",
        ),
        CheckConstraint(_in("status", SUBSCRIPTION_STATUSES), name="ck_subscriptions_status"),
        Index(
            "uq_subscription_live_user",
            "user_id",
            unique=True,
            postgresql_where=sa_text(SUBSCRIPTION_LIVE_WHERE),
        ),
        Index("ix_subscriptions_user", "user_id"),
    )


class SubscriptionPayment(Base):
    """Платёж продления или первой оплаты подписки. Отдельно от `payments` (D-55): там пакеты
    с `product_key` и `credits`, здесь периоды, чеки и частичные возвраты."""

    __tablename__ = "subscription_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # uuid4 = Idempotence-Key
    subscription_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amount_kop: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    yookassa_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    receipt_id: Mapped[str | None] = mapped_column(String(64))
    refunded_kop: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_subscription_payments_sub", "subscription_id"),)


# ── m18, волна 6: доступ на 30 дней (`24-wave6-spec.md` шаг 1) ───────────────────────────────

ACCESS_PLANS: Final = ("basic", "pro")
#: Откуда период: оплата, пересчёт Basic в Pro при переходе, ручная выдача из CRM.
ACCESS_SOURCES: Final = ("payment", "upgrade", "comp")
#: Почему период отозван: возврат денег, пересчитан в Pro, отозван оператором (только `comp`).
#: Волна 7 (m19): `deleted` — аккаунт удалён, срок сгорает (решение владельца 23.10).
ACCESS_REVOKE_REASONS: Final = ("refund", "converted", "manual", "deleted")


class AccessPeriod(Base, IdCreatedMixin):
    """Один оплаченный срок доступа (1.3). Тариф человека — период, в который попадает `now`
    (`starts_at <= now < ends_at`, не отозван): статусов и кронов нет, срок кончился — тариф
    `free` сам (security H-2). Ключ бюджета — `p{id}`, а не дата: возврат и новая покупка в тот же
    день дают новый бюджет только новым периодом (security M-4).

    `user_id` — `SET NULL`: денежная история переживает физическое удаление (BA). `payment_id`
    UNIQUE — один платёж даёт ровно один период; NULL у ручного (`comp`)."""

    __tablename__ = "access_periods"

    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    payment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payments.id", ondelete="SET NULL"), unique=True
    )
    plan: Mapped[str] = mapped_column(String(8), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: Прежний конец Basic, обрезанного переходом на Pro (1.5, п. 3); отзыв Pro его возвращает.
    ends_at_original: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Период Pro, в который пересчитан этот Basic (обрезанный или будущий).
    converted_into_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("access_periods.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(10))
    #: Номер обращения у ручного периода (`comp`) — он же причина в аудите.
    ticket: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        CheckConstraint(_in("plan", ACCESS_PLANS), name="ck_access_periods_plan"),
        CheckConstraint(_in("source", ACCESS_SOURCES), name="ck_access_periods_source"),
        CheckConstraint(
            f"revoke_reason IS NULL OR {_in('revoke_reason', ACCESS_REVOKE_REASONS)}",
            name="ck_access_periods_revoke_reason",
        ),
        # `>=`, а не `>`: переход на Pro в ту же секунду, что и оплата Basic, обрезает Basic в ноль.
        CheckConstraint("ends_at >= starts_at", name="ck_access_periods_span"),
        Index("ix_access_periods_user_ends", "user_id", "ends_at"),
    )


# ── m5: кэш цепочки рендера (§2.4) ───────────────────────────────────────────────────────────


class RenderCache(Base, IdCreatedMixin):
    """Промежуточный кадр цепочки примерки: тело + первые `steps` вещей. Новый образ стартует с
    самого длинного совпавшего префикса и не платит за него. Кадры — производные фото тела, лежат
    в приватном `tryon-cache/`; чистятся при смене тела, отзыве согласий, удалении аккаунта и
    свипом по `last_hit_at`."""

    __tablename__ = "render_cache"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    body_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(32), nullable=False)
    generation_mode: Mapped[str] = mapped_column(String(8), nullable=False)
    #: sha256 упорядоченного списка (wardrobe_item_id, garment_key, fashn_category) шагов.
    prefix_key: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Те же шаги id-шками: из sha кортежи не восстановить, а подборщику они нужны.
    item_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False)
    steps: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    s3_key: Mapped[str] = mapped_column(String(128), nullable=False)
    bytes: Mapped[int | None] = mapped_column(Integer)
    #: NOT NULL с now(): иначе свип по давности пропускал бы строки без единого попадания.
    last_hit_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index(
            "uq_render_cache_prefix",
            "user_id",
            "body_hash",
            "model_id",
            "generation_mode",
            "prefix_key",
            unique=True,
        ),
        Index("ix_render_cache_user", "user_id"),
        Index("ix_render_cache_last_hit", "last_hit_at"),
    )


# ── m9: стилист Нить (README §23) ────────────────────────────────────────────────────────────

STYLIST_AUTHORS: Final = ("user", "nit", "human")
STYLIST_KINDS: Final = ("text", "look", "chips", "system")
STYLIST_STATUSES: Final = ("queued", "answering", "done", "failed")
STYLIST_TEXT_MAX_BYTES: Final = 8000
STYLIST_PAYLOAD_MAX_BYTES: Final = 65536


class StylistMessage(Base, IdCreatedMixin):
    """Тред человека со стилистом. `author_kind='human'` — место под живых стилистов следующего
    MVP. Отправка идемпотентна по `(user_id, client_msg_id)`."""

    __tablename__ = "stylist_messages"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    author_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    client_msg_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    model: Mapped[str | None] = mapped_column(String(48))

    __table_args__ = (
        CheckConstraint(_in("author_kind", STYLIST_AUTHORS), name="ck_stylist_messages_author"),
        CheckConstraint(_in("kind", STYLIST_KINDS), name="ck_stylist_messages_kind"),
        CheckConstraint(_in("status", STYLIST_STATUSES), name="ck_stylist_messages_status"),
        CheckConstraint(
            f"octet_length(text) <= {STYLIST_TEXT_MAX_BYTES}", name="ck_stylist_messages_text_len"
        ),
        CheckConstraint(
            f"pg_column_size(payload) <= {STYLIST_PAYLOAD_MAX_BYTES}",
            name="ck_stylist_messages_payload_size",
        ),
        Index(
            "uq_stylist_messages_client_msg",
            "user_id",
            "client_msg_id",
            unique=True,
            postgresql_where=sa_text("client_msg_id IS NOT NULL"),
        ),
        Index("ix_stylist_messages_user_created", "user_id", "created_at"),
    )


class StylistMemory(Base):
    """Выжимка всего, о чём человек говорил с Нитью: уходит с каждым новым запросом, чтобы через
    неделю стилист помнил разговор (README §23.1)."""

    __tablename__ = "stylist_memory"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    facts: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    last_message_id: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            f"octet_length(summary) <= {STYLIST_TEXT_MAX_BYTES}", name="ck_stylist_memory_summary"
        ),
        CheckConstraint(
            f"pg_column_size(facts) <= {STYLIST_PAYLOAD_MAX_BYTES}", name="ck_stylist_memory_facts"
        ),
    )


# ── m15: жалоба на ответ Нити (волна 4, `18-wave4-spec.md` шаг 5) ─────────────────────────────

STYLIST_REPORT_REASONS: Final = ("body_health", "offensive", "wrong", "ads", "other")
STYLIST_REPORT_STATUSES: Final = ("new", "reviewed", "actioned")


class StylistReport(Base, IdCreatedMixin):
    """Жалоба на ответ Нити — снимком: переживает «Очистить переписку» 90 дней (решение 21.10),
    поэтому `message_id` без FK, а вопрос и ответ скопированы. Удаление аккаунта обнуляет
    `user_id`, снимок живёт свой срок. Фото из вопроса в снимок не копируется."""

    __tablename__ = "stylist_reports"

    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    question_text: Mapped[str | None] = mapped_column(Text)
    answer_text: Mapped[str | None] = mapped_column(Text)
    #: Образы словами и строка магазина — то, что она видела, без id товаров и ссылок.
    answer_looks: Mapped[list[Any] | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(48))
    prompt_v: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="new")
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(_in("reason", STYLIST_REPORT_REASONS), name="ck_stylist_reports_reason"),
        CheckConstraint(_in("status", STYLIST_REPORT_STATUSES), name="ck_stylist_reports_status"),
        CheckConstraint("octet_length(comment) <= 1200", name="ck_stylist_reports_comment_len"),
        CheckConstraint(
            f"octet_length(question_text) <= {STYLIST_TEXT_MAX_BYTES}",
            name="ck_stylist_reports_question_len",
        ),
        CheckConstraint(
            f"octet_length(answer_text) <= {STYLIST_TEXT_MAX_BYTES}",
            name="ck_stylist_reports_answer_len",
        ),
        # Одна жалоба на ответ от человека (идемпотентность ручки).
        Index(
            "uq_stylist_reports_user_message",
            "user_id",
            "message_id",
            unique=True,
            postgresql_where=sa_text("user_id IS NOT NULL"),
        ),
        Index("ix_stylist_reports_status_created", "status", "created_at"),
    )


# ── m10: стиль-профиль (мудборд в приложении, README §24) ────────────────────────────────────


class StyleProfile(Base):
    """Ответы анкеты «Стиля» и собранный профиль: палитра, силуэты, настроение, «не предлагаю».
    Слагаемые подбора образов и вкуса ленты. Отдельно от `moodboard_applications` (анкета
    лендинга, анонимная по cookie, своя ретенция)."""

    __tablename__ = "style_profiles"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    answers: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    palette: Mapped[list[Any] | None] = mapped_column(JSONB)
    silhouettes: Mapped[list[Any] | None] = mapped_column(JSONB)
    moods: Mapped[list[Any] | None] = mapped_column(JSONB)
    avoid: Mapped[list[Any] | None] = mapped_column(JSONB)
    animal: Mapped[str | None] = mapped_column(String(24))
    words: Mapped[list[Any] | None] = mapped_column(JSONB)
    collage_key: Mapped[str | None] = mapped_column(String(128))
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rebuilt_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    #: m24 (мудборд v4, шаг 2.3): её фото для мудбордов, слот → ключ приватного S3
    #: (`mood4/{user}/face1|face2|body.jpg`). Удаляются при сбросе мудборда, отзыве согласия на
    #: фото и удалении аккаунта.
    mood_photos: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # ── волна 3 (m14) ── «Собрать» нажата: профиль действует в подборе (до этого — только её
    # «не хочу» и явные цвета). Ревизия ответов: два устройства не перезаписывают друг друга.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answers_rev: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# ── m11: маркер бесплатных грантов (§3.5) ────────────────────────────────────────────────────


class FreeGrant(Base):
    """Что номер уже получил бесплатно (вау на входе, утра на ней, примерка, сборка мудборда).
    Ключ — HMAC номера на ключе рефералки, как `referrals.phone_hmac`: переживает удаление
    аккаунта и 30-дневную псевдонимизацию (D-32), иначе каждая перерегистрация давала бы новую
    «новенькую» за ≈ 120 ₽."""

    __tablename__ = "free_grants"

    phone_hmac: Mapped[str] = mapped_column(String(64), primary_key=True)
    granted: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# ── m16, волна 5: коллаж мудборда (`21-wave5-spec.md` шаги 1, 4, 9) ───────────────────────────

#: `try` — «Ещё три направления» (текст 2 теста 4, мудборд v4).
MOOD_BUILD_TRIGGERS: Final = ("first", "rebuild", "meh", "refine", "try")
MOOD_BUILD_STATUSES: Final = ("queued", "building", "done", "failed")
MOOD_BUILD_STEPS: Final = ("prompt", "plan", "draw", "check", "deferred")
MOOD_REPORT_REASONS: Final = ("not_me", "indecent", "someone_else", "other")
MOOD_REPORT_STATUSES: Final = ("new", "reviewed", "actioned")


class MoodBuild(Base, IdCreatedMixin):
    """Одна сборка коллажа: первая, пересборка, «Не очень», «Уточнить». Коллаж целиком рисует
    провайдер (решение владельца 22.10), поэтому здесь нет плиток и раскладки — только что ушло в
    генерацию и что пришло. Текущий коллаж — последняя `done`; профиль живёт в `style_profiles`.
    Лимит считается не по этой таблице, а по `feature_usage` (`mood_build`): «Сбросить» удаляет
    сборки, но не обнуляет счётчик (шаг 5)."""

    __tablename__ = "mood_builds"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    req_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trigger: Mapped[str] = mapped_column(String(12), nullable=False)
    #: Причина «Не очень» (код M11а) или что поменяли в «Уточнить».
    reason: Mapped[str | None] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="queued")
    step: Mapped[str | None] = mapped_column(String(10))
    #: Ревизия ответов на старте: поменяли посреди сборки — результат `stale`.
    answers_rev: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    collage_key: Mapped[str | None] = mapped_column(String(160))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    #: Что ушло в генерацию: версия текста, модель, зерно, версия набора референсов.
    provider: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(64))
    prompt_v: Mapped[str | None] = mapped_column(String(16))
    refs_v: Mapped[str | None] = mapped_column(String(16))
    seed: Mapped[int | None] = mapped_column(BigInteger)
    #: Id задачи у провайдера, давшей картинку.
    provider_request_id: Mapped[str | None] = mapped_column(String(64))
    #: Id ВСЕХ задач, куда ушло её фото, — и брак, и `nsfw`, и сбой (m17, гейты 22.10 M-4): из них
    #: просьба об удалении у провайдера при отзыве согласия, «Сбросить» и удалении аккаунта (4.4).
    face_request_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, server_default=sa_text("'{}'")
    )
    face_used: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    #: Согласие на фото было, но фото не ушло: `child` / `many` (проверка снимка), `unchecked`
    #: (проверки не было) или `no_photo`. Экран говорит почему (2.5).
    face_skip: Mapped[str | None] = mapped_column(String(12))
    consent_v: Mapped[str | None] = mapped_column(String(16))
    #: m23 (SPEC-3, шаг 14, C3): вещи и палитра коллажа из той же проверки Haiku — закрытые
    #: списки каталога, о человеке ни поля. В v4 не пишется (опора мостика — `plan`). Живёт и
    #: удаляется со сборкой; при отзыве «Моё лицо на коллаже» стирается у сборок с её лицом.
    collage_read: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    #: m24 (мудборд v4, шаг 2.3): замысел тройки — текст беседы и структура (названия, вещи
    #: образов в словарях каталога, вердикт по каждому фото). О ней ни поля. Вход мостика (шаг 3).
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    #: m24: мудборды тройки по порядку — `{n, status, key, w, h}`; `collage_key` = первый готовый.
    boards: Mapped[list[Any] | None] = mapped_column(JSONB)
    #: Оплаченных вызовов генерации, включая брак (деньги — в `feature_usage`).
    gen_paid: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(_in("trigger", MOOD_BUILD_TRIGGERS), name="ck_mood_builds_trigger"),
        CheckConstraint(_in("status", MOOD_BUILD_STATUSES), name="ck_mood_builds_status"),
        Index("uq_mood_builds_user_req", "user_id", "req_id", unique=True),
        # Одна живая сборка на человека: второе устройство получает 409, а не вторую генерацию.
        Index(
            "uq_mood_builds_user_live",
            "user_id",
            unique=True,
            postgresql_where=sa_text("status IN ('queued', 'building')"),
        ),
        Index("ix_mood_builds_user_id_desc", "user_id", sa_text("id DESC")),
    )


class MoodReport(Base, IdCreatedMixin):
    """Жалоба на коллаж (шаг 9.4, Google Play: жалоба на ИИ-контент). Снимком ключа коллажа:
    `build_id` без FK — жалоба живёт свои 90 дней и после «Сбросить»."""

    __tablename__ = "mood_reports"

    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    build_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    collage_key: Mapped[str | None] = mapped_column(String(160))
    face_used: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    model: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="new")
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(_in("reason", MOOD_REPORT_REASONS), name="ck_mood_reports_reason"),
        CheckConstraint(_in("status", MOOD_REPORT_STATUSES), name="ck_mood_reports_status"),
        CheckConstraint("octet_length(comment) <= 1200", name="ck_mood_reports_comment_len"),
        Index(
            "uq_mood_reports_user_build",
            "user_id",
            "build_id",
            unique=True,
            postgresql_where=sa_text("user_id IS NOT NULL"),
        ),
        Index("ix_mood_reports_status_created", "status", "created_at"),
    )
