"""Контракт фоновой примерки одной вещи (SWAP 2.0, волна 3, `14-wave3-spec.md` шаг 5). Источник
правды для TS-зеркала `mobile/src/types/tryonSaved.ts`."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

TryonSurface = Literal["feed", "stars", "product", "look_card"]
TryonFunding = Literal["free", "budget", "d55"]
TryonState = Literal["queued", "rendering", "ready", "partial", "failed", "consent_missing"]


class TryonTargetIn(BaseModel):
    """Цель — ровно одна вещь: товар магазина или вещь её Шкафа."""

    model_config = ConfigDict(extra="forbid")

    product_id: int | None = None
    wardrobe_item_id: int | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> TryonTargetIn:
        if (self.product_id is None) == (self.wardrobe_item_id is None):
            raise ValueError("нужна ровно одна цель")
        for v in (self.product_id, self.wardrobe_item_id):
            if v is not None and not 1 <= v <= 2**62:
                raise ValueError("id вне диапазона")
        return self


class TryonSavedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Ключ идемпотентности: повтор того же запроса отдаёт текущее состояние и ничего не списывает.
    req_id: UUID
    target: TryonTargetIn
    surface: TryonSurface


class TryonCounterRead(BaseModel):
    """«Осталось N из M» на кнопке после этого запуска."""

    left: int
    total: int


class TryonSavedRead(BaseModel):
    look_id: int
    state: TryonState
    #: Чем оплачено — только в ответе на запуск; при чтении — `None`.
    funding: TryonFunding | None = None
    counter: TryonCounterRead | None = None
    poll_after_ms: int
    #: Готовый кадр (пресайн на каждом чтении).
    result_url: str | None = None
    #: Готовую уже показали в ленте (`looks.surfaced_at`) — вставка не повторяется.
    seen: bool = False
    product_id: int | None = None
    wardrobe_item_id: int | None = None
    #: «Примеряю пальто на тебе»: категория в винительном, без названия вещи.
    word: str | None = None
    #: «ты в юбке», «ты с сумкой» (13е′): предлог и падеж для подписи готовой примерки. Слова нет
    #: в словаре — `None`, подпись тогда только с магазином.
    on_you: str | None = None
    #: «ты в пальто SELA» — магазин товара.
    store: str | None = None
    #: Запуск вернул уже готовую или идущую примерку той же вещи на той же фигуре (26.10): без
    #: списания и без нового образа. Лента открывает готовый образ.
    reused: bool = False
