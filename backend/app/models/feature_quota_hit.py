"""FeatureQuotaHit — «упёрлись в лимит»: человек, фича, день (D-138 (draft)).

Отвечает на вопрос листа «Фичи»: «если в лимит никто не упёрся — платить было не за что». Одна
строка на (человек, фича, MSK-день), сколько бы раз за день он ни получил отказ: метрика считает
ЛЮДЕЙ, а не отказы (BA-гейт 02 §2.4). Пишется из обработчика ошибок (`core/errors.py`) для любого
`QuotaHit`, поэтому эндпоинты об этом не знают.

Значения `feature`: item_upload · wardrobe_add · wardrobe_add_feed (429, дневной кап импорта
из ленты, D-142) · wardrobe_add_shop (429, дневной кап товаров магазина в шкафу, 22.09) ·
detect · tryon_feed (402, кончились примерки) ·
tryon_look_day (429, дневной кап) · tryon_look_credits (402, кошелёк образов) · daily_look
(кап отрисовок, наружу не выходит — пишется руками в `_enqueue_renders`).

FK CASCADE: агрегат ПД-нейтрален, но привязан к человеку — с удалением аккаунта строки уходят.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FeatureQuotaHit(Base):
    __tablename__ = "feature_quota_hits"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    feature: Mapped[str] = mapped_column(String(32), primary_key=True)
    hit_on: Mapped[date] = mapped_column(Date, primary_key=True)

    __table_args__ = (Index("ix_feature_quota_hits_feature_hit_on", "feature", "hit_on"),)
