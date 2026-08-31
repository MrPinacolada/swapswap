"""UserCategoryTaste — ночной агрегат вкусового профиля (feed-signals.md §3.2 + §12.3).

Полный пересчёт из сырья `item_interactions` за окно 90 дней (не инкремент — идемпотентен и
позволяет пересчитать без выпавших из охвата по построению, legal §6 п.4). Пишется срезами по
сезону: сырьё умирает в 90 дней, сезонный вкус живёт здесь (TasteSeason в PK).

Лесенка глубоких исходов (§12.3) — глубочайшая стадия на пару (user, item), не сумма; негативный
исход сторнирует позитив своей цепочки. Считается тем же кроном джойнами deals +
wardrobe_items(source_type=FEED_ITEM); `taste_score` = Σ по парам weight × затухание
2^(−age_days/30).

для ВСЕХ ЖИВЫХ юзеров с сырьём (D-127, owner 2026-08-28: основание договорное, opt-in Цели 11
снят), а крон первым шагом сносит агрегат тех, кого в охвате больше нет — выпадение из охвата =
удаление профиля, не заморозка (§6 п.4). Мьюты (§12.5) и сессионные данные сюда НЕ попадают —
файрвол-тест §12.7.

Механизма «отзыв согласия» в продукте НЕТ: он был снят вместе с opt-in'ом (D-127), и прежняя
редакция этого докстринга описывала защиту, которой не существует. Единственный сегодняшний путь
выпасть из охвата — удалить аккаунт.

⚠️ CASCADE на `user_id` при этом НЕ срабатывает: удаление аккаунта мягкое, строка `users`
остаётся (тот же промах, что ловили с гардеробом). Агрегат ушедшего сносят ДВА независимых пути:
`retention.purge_deleted_user_signals` (03:00, по grace) и первый шаг ночного пересчёта
(`feed_signals._opted_users_subq`, 03:20 — там grace не ждут вовсе). Окно 90 дней вымывает старое
само (§3.3).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import TasteSeason


class UserCategoryTaste(Base):
    __tablename__ = "user_category_taste"

    # Композитный PK (user, category, season) — upsert-ключ пересчёта; суррогатный id не нужен,
    # на строку никто не ссылается.
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    category_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    season: Mapped[TasteSeason] = mapped_column(
        Enum(TasteSeason, name="taste_season"), primary_key=True
    )
    # Снимок группы атомика (для group-level backoff'а фазы 4 — редкие атомики сжимаются к
    # групповому прайору, deck-spec §12).
    group_key: Mapped[str] = mapped_column(String(40), nullable=False)

    # Beta-сжатые доли решений (FAVORITE / SKIP) — прайор в Settings (taste_prior_*).
    favorite_rate: Mapped[float] = mapped_column(Float, nullable=False)
    skip_rate: Mapped[float] = mapped_column(Float, nullable=False)
    # Средний dwell по строкам с ненулевым замером; NULL — замеров не было (старый APK).
    dwell_avg_ms: Mapped[float | None] = mapped_column(Float)
    zoom_rate: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    # Решения (FAVORITE + SKIP) в срезе — знаменатель долей; потребители фазы 4 гейтятся по нему.
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    # Лесенка §12.3: счётчики пар (user, item) по их ГЛУБОЧАЙШЕЙ стадии в срезе.
    ladder_favorited: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ladder_requested: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ladder_completed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ladder_wardrobe: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Негативные терминалы (сторно позитива своей цепочки): отказ ПОСЛЕ AGREED только при
    # cancelled_by = receiver (отмена дарителем вкус получательницы не характеризует) и спор.
    ladder_cancelled: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ladder_disputed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Σ weight × 2^(−age_days/30) по парам лесенки — сводный вкусовой скор среза.
    taste_score: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
