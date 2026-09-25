"""UserStoreTaste — ночной агрегат «насколько человеку нравится магазин» (D-0.49, фаза B,
21-feed-personalisation §3а.1).

Считается тем же кроном, что `UserCategoryTaste` (`feed_signals.recompute_taste`), из тех же пар
лесенки магазинов — сердце +1, скип −0.5, товар в гардеробе +2, уход в магазин +4 — с тем же
затуханием 2^(−дни/30), но суммой по `store_id`, а не по атомику. Полный пересчёт, не инкремент:
таблица целиком — функция сырья за окно `interaction_retention_days`, поэтому стоит сырью
выйти из окна, и строка исчезает сама.

Без сезона намеренно: любовь к магазину не сезонна, а срезы по сезону завели бы вторую таблицу
ради разницы, которой нет.

В ленте — слагаемое `shop_w_store × raw/(|raw| + shop_store_soft_k)` (`shop_service.feed`), и
вес малый: квота «не больше N подряд от магазина» остаётся жёстким пределом, любимый магазин
поднимается ВНУТРИ своего яруса, а не забирает страницу.

Охват — только живые аккаунты (выключателя «не подстраивать» нет, владелец 23.09): ночной пересчёт
первым шагом сносит строки всех, кого в охвате нет (§6 п.4: выпадение из охвата — удаление
профиля, не заморозка). CASCADE на `user_id` при мягком удалении аккаунта не срабатывает — как и
у `UserCategoryTaste`, строки ушедших подбирают `account_service.delete_account` (сразу),
`retention.purge_deleted_user_signals` (по grace) и сам пересчёт.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class UserStoreTaste(Base):
    __tablename__ = "user_store_taste"

    # Композитный PK (user, store) — ключ пересчёта; на строку никто не ссылается.
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    store_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="CASCADE"), primary_key=True
    )
    # Σ weight × 2^(−age_days/30) по парам лесенки магазинов этого магазина.
    taste_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
