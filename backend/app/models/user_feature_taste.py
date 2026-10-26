"""UserFeatureTaste — ночная ПОДЛОЖКА живого профиля ленты (план ленты 25.09, Ф2).

Основной механизм учёбы — живая свёртка на каждом курсоре (`services/feed_profile.py`): подложка
плюс события после её водяного знака `as_of`. Ночь только пересчитывает подложку: инкрементально
тех, у кого есть события после их `as_of`, раз в неделю — всех (от дрейфа окна 90 дней).

Числа строки — НЕЗАТУХШИЕ на `as_of` суммы по решениям пар (человек, вещь/товар); затухание
2^(−(now − as_of)/30 дн) применяется при чтении. Одно решение на пару (максимальная стадия, как в
`workers/feed_signals`), вес важности w и градуированный исход y ∈ [0, 1] (внимание, Ф2):
- `p` = Σ w·y·затухание — «наблюдалось»;
- `e` = Σ w·coec(seq)·затухание — СЫРОЕ ожидание, без базы r_u. База (личная доля источника,
  Даром и Shop раздельно) умножается при чтении из живых сумм, поэтому живой профиль — функция
  событий, а не того, когда прошла ночь. Решения Shop лежат отдельными строками (`atom@shop`):
  у Shop своя база. Иерархия (атомик относительно группы, цвет относительно атомика) тоже при
  чтении: у атомика ровно одна группа (ê_атомика = ρ_группы · ê), а атрибуты вещи (Ф4) хранятся В
  ПАРЕ с атомиком (`value = "RED|DRESSES_DRESSES"`) — это и есть «один проход backfitting по
  агрегату»;
- `n` — число решений с затуханием.

Служебные строки (feature начинается с `_`):
- `_base` / value = источник (`shop`; `darom` удалён m20 25.10): p = Σ w·y, e = Σ w (с затуханием) —
  из них при чтении база r_u = (p + k·r_pop)/(e + k);
- `_lane` / value = "": n = число решений линии (доверие T(n));
- `_dwell` / value = "own": p = ln медианы dwell, e = ln p75, n = число замеров (≤ окна) — личное
  распределение внимания по линии (BA: перцентиль per (user, lane)). Оно обновляется ночью: с
  включённым вниманием ночной пересчёт перекалибрует y/w решений под новую норму — это
  единственное, что ночь меняет в живом профиле, кроме популяционных норм.

`season` — сезон решения (для атомика чтение взвешивает сезоны, как лента Shop), у служебных строк
— сезон `as_of`. `lane` — линия по вещи (ADULT / KIDS_SHOP): детское не течёт во
взрослое и обратно.

Удаление аккаунта: CASCADE не срабатывает (удаление мягкое) — строки сносят `account_service`
сразу, `retention.purge_deleted_user_signals` (`_drain_by_user`) как страховка и ночной пересчёт
первым шагом (снос вне `_opted_users_subq`). `user_category_taste` / `user_store_taste` остаются
для совместимости, пока Shop их читает.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import TasteLane, TasteSeason


class UserFeatureTaste(Base):
    __tablename__ = "user_feature_taste"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    lane: Mapped[TasteLane] = mapped_column(
        Enum(TasteLane, name="taste_lane", native_enum=False, length=16), primary_key=True
    )
    feature: Mapped[str] = mapped_column(String(24), primary_key=True)
    value: Mapped[str] = mapped_column(String(96), primary_key=True)
    season: Mapped[TasteSeason] = mapped_column(
        Enum(TasteSeason, name="taste_season"), primary_key=True
    )
    p: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    e: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    n: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Водяной знак прогона: ночь читала события `created_at ≤ as_of`, живая свёртка — `> as_of`.
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
