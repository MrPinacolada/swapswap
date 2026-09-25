"""UserCategoryTaste — ночной агрегат вкусового профиля (feed-signals.md §3.2 + §12.3).

Полный пересчёт из сырья `item_interactions` за окно 90 дней (не инкремент — идемпотентен и
позволяет пересчитать без выпавших из охвата по построению, legal §6 п.4). Пишется срезами по
сезону: сырьё умирает в 90 дней, сезонный вкус живёт здесь (TasteSeason в PK).

Лесенка глубоких исходов (§12.3) — глубочайшая стадия на пару (user, item), не сумма; негативный
исход сторнирует позитив своей цепочки. Считается тем же кроном джойнами deals +
wardrobe_items(source_type=FEED_ITEM); `taste_score` = Σ по парам weight × затухание
2^(−age_days/30).

H5 (план ленты 25.09): ранжирование читает НЕ `taste_score`, а долю «наблюдалось/ожидалось».
Сумма «сердце +1 / скип −0,5» переворачивала вкус: 6 сердец из 30 показов давали −6, а ни разу не
показанная категория — 0. Теперь у среза три числа с одним определением на обе ленты — каждая пара
(человек, вещь/товар) даёт ровно одно решение со своим весом важности w и исходом y ∈ {0, 1}:
- `p` = Σ w·y·затухание — «наблюдалось»;
- `e` = Σ w·затухание — «показано и решено» (поэтому p ≤ e);
- `e_hat` = Σ w·r_u·затухание — «ожидалось»: r_u — личная база источника (Даром и Shop раздельно)
  со сглаживанием к популяционной;
- `n` — число решений с затуханием (доверие T(n) = n/(n+5)).
Лента берёт lift = log2((p + m)/(e_hat + m)) с клипом ±1. `taste_score` и счётчики лесенки
пишутся по-прежнему, но ранжирование их больше не читает.

Ключ среза — (user, lane, атомик, сезон, ГОД ЗАХОДА сезона) (SEAS): прошлогодняя зима — свой срез,
новая зима его не затирает, а срез прошедшего сезона замораживается после `taste_season_freeze_days`
и ретеншном сырья больше не подъедается. `lane` — линия профиля по вещи (ADULT / KIDS_DAROM /
KIDS_SHOP, K-LEAK).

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
from app.models.enums import TasteLane, TasteSeason


class UserCategoryTaste(Base):
    __tablename__ = "user_category_taste"

    # Композитный PK (user, lane, category, season, season_year) — upsert-ключ пересчёта;
    # суррогатный id не нужен, на строку никто не ссылается.
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    lane: Mapped[TasteLane] = mapped_column(
        Enum(TasteLane, name="taste_lane", native_enum=False, length=16),
        primary_key=True,
        default=TasteLane.ADULT,
        server_default=TasteLane.ADULT.value,
    )
    category_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    season: Mapped[TasteSeason] = mapped_column(
        Enum(TasteSeason, name="taste_season"), primary_key=True
    )
    # Год ЗАХОДА сезона (`TasteSeason.year_of`): зима 2026 — это декабрь 2026 и январь–февраль 2027.
    season_year: Mapped[int] = mapped_column(Integer, primary_key=True)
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

    # H5: наблюдалось / показано / ожидалось / число решений — см. докстринг модуля.
    p: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    e: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    e_hat: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    n: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
