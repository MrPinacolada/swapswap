"""AcquisitionClick — клик «поставить приложение» на лендинге с UTM-метками источника.

Мост «реклама → регистрация» (owner 2026-08-12): UTM живут в браузере на лендинге, а
регистрация происходит в приложении — установка рвёт цепочку. Лендинг шлёт сюда каждый клик
скачивания (и приземление QR на /get) с метками; при создании юзера бэк ищет свежий клик с
тем же IP (окно 72 часа) и штампует источник в `User.acq_*`. Атрибуция ПРИМЕРНАЯ by design:
CGNAT оператора может свести чужие клики на один IP — для альфы в одной Казани это принятая
погрешность, а не баг.

IP хранится ХЭШЕМ, не сырым: дух D-60 — псевдонимизация анонимного потока; для матчинга
равенства хэша достаточно. С P2.7 это HMAC-SHA256 с секретом вне БД
(`acquisition_ip_hmac_secret`), а не голый sha256: пространство IPv4 - 2^32 значений, и без
ключа хэш перебирается за минуты на бытовой видеокарте (legal-гейт 2026-09-07 §2.1).
Строки старше `acquisition_clicks_retention_days` (дефолт 7) чистит retention-воркер: окно
матчинга 72 часа, дальше это просто накопление псевдонимизированных ПД без цели. Долгую
память держит `AcquisitionDaily` ниже - агрегат без ip_hash, то есть не ПД вовсе.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import Date, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class AcquisitionClick(Base, IdCreatedMixin):
    __tablename__ = "acquisition_clicks"

    ip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    utm_source: Mapped[str | None] = mapped_column(String(64))
    utm_medium: Mapped[str | None] = mapped_column(String(64))
    utm_campaign: Mapped[str | None] = mapped_column(String(64))
    utm_content: Mapped[str | None] = mapped_column(String(64))
    # P2.1: ключевая фраза кампании (макрос `{keyword}` Директа). 128, а не 64 как у остальных
    # меток: фразы длиннее меток («пункт приема вещей для малоимущих казань»), и при 64 разные
    # фразы схлопнулись бы в общий префикс и склеились в одну строку отчёта (BA A1-FR-02).
    #
    # ⚠️ Правило legal-гейта §2.1, важнее самой колонки: в `utm_term` разрешён ТОЛЬКО `{keyword}`
    # (наш собственный справочник фраз). Макрос поискового запроса затащил бы сюда произвольный
    # пользовательский ввод, и состав ПД изменился бы молча, без единой строки кода с нашей стороны.
    utm_term: Mapped[str | None] = mapped_column(String(128))
    # Идентификатор клика площадки: значение + ИМЯ параметра, из которого оно взято
    # (`yclid` | `gclid` | `vk_clickid`). Пара, а не колонка на площадку: иначе каждая новая
    # площадка требовала бы миграции таблицы, живущей под retention-политикой, и переписывания
    # отчёта. Имя приходит из allowlist в коде лендинга, поэтому владелец может добавить макрос,
    # не дожидаясь релиза (BA A1-FR-01).
    click_id: Mapped[str | None] = mapped_column(String(128))
    click_id_kind: Mapped[str | None] = mapped_column(String(16))
    # Какая кнопка/приземление: download_apk / download_app_store / get_ios / get_android …
    platform: Mapped[str | None] = mapped_column(String(32))

    # Матчинг «последний клик с этого IP за 72ч» — ровно этот составной индекс.
    __table_args__ = (Index("ix_acquisition_clicks_ip_created", "ip_hash", "created_at"),)


class AcquisitionDaily(Base, IdCreatedMixin):
    """P5.1: «кампания × день → кликов × атрибуцированных регистраций». Живёт БЕССРОЧНО.

    Рекомендация legal-гейта §2.2 п. 4 вместо подъёма ретеншна сырых строк: постмортем
    месячной давности читает не отдельные клики, а именно эту сетку, а без `ip_hash` и без
    какой-либо связи с человеком строка персональными данными не является вовсе - значит не
    требует ни цели, ни основания, ни срока.

    Чего здесь СОЗНАТЕЛЬНО нет: `ip_hash`, `utm_term` и `click_id`. Первый - ПД; вторые два
    сузили бы ключ до одной регистрации на строку, то есть вернули бы сюда данные о конкретном
    человеке через чёрный ход (тот же довод, по которому `utm_term` не входит в ключ
    группировки отчёта, BA A1-FR-07).

    Заполняется retention-джобой ДО удаления сырых строк, идемпотентно: сворачиваются только
    целые UTC-сутки, а пересчёт берёт GREATEST(старое, новое) - число за прошедший день может
    только расти, меньшее значение значит «часть сырья уже удалена», а не «стало меньше»
    (код-ревью 2026-09-07) - см. `acquisition_service.rollup_daily`.
    """

    __tablename__ = "acquisition_daily"

    day: Mapped[date] = mapped_column(Date, nullable=False)
    # NOT NULL с пустой строкой вместо NULL, и это не косметика: в PostgreSQL NULL не равен
    # NULL, поэтому под уникальным индексом ниже связки «без меток» плодили бы по строке на
    # каждый пересчёт вместо одной. Пустая строка здесь читается как «метки не было».
    utm_source: Mapped[str] = mapped_column(String(64), server_default="", nullable=False)
    utm_medium: Mapped[str] = mapped_column(String(64), server_default="", nullable=False)
    utm_campaign: Mapped[str] = mapped_column(String(64), server_default="", nullable=False)
    utm_content: Mapped[str] = mapped_column(String(64), server_default="", nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Регистрации, у которых сматчился ЭТОТ ключ и которые созданы в этот день. Считается по
    # `users.acq_*`, а не по кликам: клик сам по себе о регистрации ничего не знает.
    attributed_users: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    __table_args__ = (
        # Один ряд на (день × связку меток): уникальность и есть механизм идемпотентного
        # пересчёта (upsert по этому индексу).
        Index(
            "uq_acquisition_daily_key",
            "day",
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_content",
            unique=True,
        ),
    )
