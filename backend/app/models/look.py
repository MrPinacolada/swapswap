"""Look — образ: набор вещей гардероба по слотам (D-66). 1:N через LookItem.

Один и тот же тип держит ДВА вида образов, и различает их `daily_on`:

- `daily_on IS NULL` — образ, который человек собрал и сохранил сам. Считается в кап.
- `daily_on = <дата>` — предложение автоподбора на эту дату (§3.3). В кап НЕ считается.

Владелец выбрал писать образы дня в ту же таблицу (2026-08-25), вопреки рекомендации гейтов делать
их эфемерными. Разделение полем — цена этого решения: без него ежедневные подсказки забили бы кап в
20 образов за три недели и вытеснили бы сохранённое. Побочная выгода, ради которой отдельную
таблицу «что показывали» заводить не пришлось: строки образов дня САМИ и есть история показов —
из них читается и ротация («что уже выпадало»), и стабильность карточки в течение дня.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class Look(Base, IdCreatedMixin):
    __tablename__ = "looks"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(120))
    # §3.3: дата, на которую сгенерирован образ дня. NULL = сохранённый образ (см. docstring).
    daily_on: Mapped[date | None] = mapped_column(Date)
    # §4.1: последний результат примерки цепочкой — S3-КЛЮЧ (presign на чтении, как фото вещей),
    # чтобы результат переживал рестарт приложения и обрыв WS. failed_slot != NULL = кадр
    # частичный (этот слот надеть не вышло). Перезаписывается каждым новым прогоном.
    tryon_result_key: Mapped[str | None] = mapped_column(String(255))
    tryon_failed_slot: Mapped[str | None] = mapped_column(String(16))
    # На КОМ нарисован кадр: True — готовая фигура (наш сток из публичного бакета), False — своё
    # фото человека. Пишется воркером вместе с `tryon_result_key`, потому что потом это не
    # восстановить: фигуру человек меняет, а кадры переживают смену (D-123). Нужно CRM: композит
    # на своём фото по согласию «виден только самому пользователю», и судить по ТЕКУЩЕЙ фигуре
    # нельзя — переключился с своего фото на сток, и кадр на его теле показался бы (security
    # review 2026-09-04). NULL — легаси-строка до колонки; CRM тогда закрывается осторожно.
    rendered_on_preset: Mapped[bool | None] = mapped_column(Boolean)
    # Аудит 2.9: возврат списания за неудавшуюся примерку обязан быть идемпотентным. Возврат
    # LOOK-кредита защищён ключом в журнале, а бесплатная квота — простой счётчик на юзере, и
    # ретрай ARQ-задачи возвращал её ВТОРОЙ раз (лишний бесплатный лук). Флаг — durable-маркер
    # «за эту примерку уже вернули», переживающий и ретрай, и рестарт воркера.
    tryon_charge_refunded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # D-119: показывать ли силуэт формы под вещами. Свойство ОБРАЗА, а не настройка приложения
    # (owner 2026-08-26): у образа из платья силуэт помогает, у образа из одних аксессуаров мешает,
    # и общий тумблер заставлял бы выбирать одно на всё.
    # D-120: из какого образа дня сделана эта копия. Уникальность пары (владелец, источник) —
    # единственное, что делает сохранение идемпотентным: без неё второй тап по «Сохранить в образы»
    # кладёт в лукбук второй такой же образ и съедает слот из двадцати.
    src_look_id: Mapped[int | None] = mapped_column(BigInteger)
    mannequin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # B-77 этап 2 / §5 п.1: образ собран МИМО погоды (аварийный ослабленный проход подбора) —
    # честная подпись вместо молчания. До колонки флаг жил только в `Outfit.off_weather` и умирал
    # при записи строки: бадж пересчитывается по ТЕКУЩЕЙ погоде и у такого образа может честно
    # молчать «в этом норм». Бэкфилл легаси-строкам не нужен (BA FR-3.1): строки образов дня
    # живут ≤ LOOKBACK_DAYS=14 и уходят с чисткой, а «сохранённые» образы, созданные до колонки,
    # погодных полей не получали вовсе — слота подписи для них структурно не существует.
    off_weather: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # D-121: человек убрал ЭТО предложение из ленты. Только для образов дня: свои образы удаляются
    # насовсем, там удалять и нечего беречь. Строка не удаляется намеренно — она же и есть память
    # ротации (`_recently_shown` / `_shown_combos`), и без неё отвергнутый состав через несколько
    # дней вернулся бы как новый.
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # ЧТО УВИДЕЛ ЧЕЛОВЕК, и почему это вообще колонка (owner 2026-09-04). Подпись под кадром
    # («Сейчас +17° · облачно · будет прохладно») пересчитывается на КАЖДОМ открытии по свежей
    # погоде — в этом её смысл на экране и её же беда для разбора: снимок погоды живёт в Валки час
    # и никуда не пишется, поэтому назавтра восстановить, что стояло под кадром, нечем. Владелец
    # смотрит выдачу в CRM спустя дни и должен видеть ТУ подпись, а не сегодняшнюю.
    #
    # Пишется РОВНО ОДИН РАЗ, на первой выдаче слейта с погодой, и больше не трогается: вопрос
    # «что показали в то утро» имеет один ответ, а перезапись превратила бы его в «что показали
    # последний раз», то есть в ту же несохранённую текучку, от которой колонка и заводилась.
    # Внутри — сырые величины, готовая фраза и баллы вещей на тот момент (`look_caption`,
    # `api/wardrobe._remember_shown`). Баллы снимком, потому что у вещи потом могут переопределить
    # утепление или категорию, и пересчёт задним числом соврал бы про принятое решение.
    shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shown_as: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # ── SWAP 2.0, волна 0 (m7) ──
    # Откуда образ: собран руками, образ дня, образ недели, онбординг, Нить, образ под знак.
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="manual", server_default="manual"
    )
    # «Нравится / Не очень» и причины «не очень» (8а): источник «из любимых» при исчерпанном
    # бюджете и сигнал подборщику.
    reaction: Mapped[str | None] = mapped_column(String(8))
    reaction_reasons: Mapped[list[str] | None] = mapped_column(JSONB)
    reacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # «К образу» — вещь магазина в системном образе (README §27, мостик в партнёрку).
    shop_slot_product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL")
    )
    # Видео образа (вход и образ недели; приватный `tryon-video/`).
    video_key: Mapped[str | None] = mapped_column(String(128))
    # ── SWAP 2.0, волна 1 (w1-m1) ── статус примерки, пишет воркер цепочки. NULL — рендер не
    # заказывали (сохранённые образы, старые строки). Из него выводятся экраны входа и «Сегодня».
    render_state: Mapped[str | None] = mapped_column(String(16))
    # Повторы примерки входа после сбоя провайдера (не больше 2, спека §2.4 п. 7).
    render_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    video_state: Mapped[str | None] = mapped_column(String(12))
    # ── SWAP 2.0, волна 3 (m14) ── фоновая примерка на сохранённой фигуре: ключ повтора запроса
    # (`POST /tryon/saved`, одно списание на ключ) и отметка «готовая уже показана в ленте».
    client_req_id: Mapped[str | None] = mapped_column(String(36))
    surfaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        # Выборка «слейт на сегодня» и «что показывали за последние дни» — обе по (юзер, дата).
        # Частичный: сохранённых образов это не касается, а их подавляющее большинство строк.
        # Частичный: источник есть только у копий, а их единицы на фоне всех образов.
        Index(
            "uq_looks_user_client_req",
            "user_id",
            "client_req_id",
            unique=True,
            postgresql_where=text("client_req_id IS NOT NULL"),
        ),
        Index(
            "uq_look_copy_source",
            "user_id",
            "src_look_id",
            unique=True,
            postgresql_where=text("src_look_id IS NOT NULL"),
        ),
        Index(
            "ix_looks_user_daily",
            "user_id",
            "daily_on",
            postgresql_where=text("daily_on IS NOT NULL"),
        ),
        CheckConstraint(
            "kind IN ('manual', 'daily', 'week', 'onboarding', 'stylist', 'stars', 'tryon')",
            name="ck_looks_kind",
        ),
        CheckConstraint(
            "reaction IS NULL OR reaction IN ('like', 'meh')", name="ck_looks_reaction"
        ),
        Index("ix_looks_user_kind_created", "user_id", "kind", "created_at"),
        CheckConstraint(
            "render_state IS NULL OR render_state IN "
            "('queued', 'rendering', 'ready', 'partial', 'failed', 'consent_missing')",
            name="ck_looks_render_state",
        ),
        CheckConstraint(
            "video_state IS NULL OR video_state IN "
            "('off', 'queued', 'rendering', 'ready', 'failed')",
            name="ck_looks_video_state",
        ),
    )
