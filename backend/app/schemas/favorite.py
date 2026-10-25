"""Сохранённые товары Shop (D-0.36): контракт `GET /favorites/all` и счётчика на сердце."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.shop import ShopProductCard

# ── D-0.36: единое избранное «вещи + товары» (08-ui-final §1.5, экран 17) ──────────────────


class FavoriteProductRead(ShopProductCard):
    """Сохранённый товар (D-0.21). Карточка та же, что в ленте, плюс цена на момент сохранения:
    `price_drop` = saved − current, только если > 0 — чип «Дешевле на N ₽» без зачёркнутой цены
    (D-0.25). `sold_out` — штамп «РАСПРОДАНО»: товара нет в фиде два снятия подряд или магазин
    выключен; строка остаётся, кнопка «Смотреть» гаснет."""

    saved_price: int
    current_price: int
    price_drop: int | None = None
    sold_out: bool
    # false = ещё не просмотрен во вкладке (входил в счётчик на сердце до `POST /favorites/seen`).
    seen: bool
    # Шкаф 2.0, «Из магазинов» (волна 2, 1.1): атомик для чипов категорий и «В образах · N».
    # Необязательные: старые клиенты их не читают.
    category_key: str | None = None
    looks_count: int = 0


class FavoriteEntryRead(BaseModel):
    """Элемент `GET /favorites/all`. Порядок — по `saved_at`, новые первыми. `kind` один (вещей
    Даром нет с 25.10); поле оставлено, чтобы клиент различал виды, если появится второй."""

    kind: Literal["product"]
    saved_at: datetime
    product: FavoriteProductRead


class FavoritesUnseenRead(BaseModel):
    # Счётчик на сердце в баре (D-0.21): сохранённые товары, не просмотренные во вкладке.
    # Гасится `POST /favorites/seen`. 0 при выключенном Shop.
    count: int = Field(ge=0)
