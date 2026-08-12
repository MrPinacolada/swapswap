"""AcquisitionClick — клик «поставить приложение» на лендинге с UTM-метками источника.

Мост «реклама → регистрация» (owner 2026-08-12): UTM живут в браузере на лендинге, а
регистрация происходит в приложении — установка рвёт цепочку. Лендинг шлёт сюда каждый клик
скачивания (и приземление QR на /get) с метками; при создании юзера бэк ищет свежий клик с
тем же IP (окно 72 часа) и штампует источник в `User.acq_*`. Атрибуция ПРИМЕРНАЯ by design:
CGNAT оператора может свести чужие клики на один IP — для альфы в одной Казани это принятая
погрешность, а не баг.

IP хранится ХЭШЕМ (sha256), не сырым: дух D-60 — псевдонимизация анонимного потока; для
матчинга равенства хэша достаточно. Строки старше 7 дней чистит retention-воркер: окно
матчинга 72 часа, дальше это просто накопление псевдонимизированных ПД без цели.
"""

from __future__ import annotations

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class AcquisitionClick(Base, IdCreatedMixin):
    __tablename__ = "acquisition_clicks"

    ip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    utm_source: Mapped[str | None] = mapped_column(String(64))
    utm_medium: Mapped[str | None] = mapped_column(String(64))
    utm_campaign: Mapped[str | None] = mapped_column(String(64))
    utm_content: Mapped[str | None] = mapped_column(String(64))
    # Какая кнопка/приземление: download_apk / download_app_store / get_ios / get_android …
    platform: Mapped[str | None] = mapped_column(String(32))

    # Матчинг «последний клик с этого IP за 72ч» — ровно этот составной индекс.
    __table_args__ = (Index("ix_acquisition_clicks_ip_created", "ip_hash", "created_at"),)
