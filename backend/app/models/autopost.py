"""Автопостинг в Telegram-канал (D-175 образ дня, D-176 сделка Даром).

Спека — `docs/research/tg-autopost-2026-10-07/README.md` §1. Четыре таблицы:

- `autopost_text_templates` — шаблоны подписи с плейсхолдерами `{{name}}`, правит супер-админ;
- `autopost_creative_templates` — подложки креативов. Неизменяемы: залиты скриптом один раз,
  новый дизайн = новый `key`, выключение — только `is_active`;
- `post_looks` — снимок образа из поста, на него ведёт диплинк `swap://look/<public_id>`;
- `autopost_posts` — пост: черновик → одобрение → канал.

`kind` и `status` — строки с CHECK, а не PG-enum: значения строчные (так они записаны в спеке
и в частичных индексах), а откат миграции не тащит за собой `DROP TYPE`.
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
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

#: D-184: третий вид — рубрика знака. Миграция `a9f2c4e7d1b3` импортирует эти константы (alembic
#: и так грузит `app.models` ради метаданных), поэтому модель и миграция держат одну строку.
KIND_CHECK = "kind IN ('daily_look', 'deal_done', 'zodiac_look')"
_KIND_CHECK = KIND_CHECK
#: Условие частичного индекса «один образ на день» (модель и миграция берут одну строку).
DAILY_LOOK_DAY_WHERE = (
    "kind = 'daily_look' AND status NOT IN ('rejected', 'expired') AND NOT out_of_turn"
)
_STATUS_CHECK = (
    "status IN ('draft', 'approved', 'publishing', 'published', 'failed', 'rejected', "
    "'expired', 'removed')"
)

#: D-184: ключи 12 знаков в порядке круга (от Овна). Источник правды для CHECK в базе; профили
#: `assets/autopost/zodiac-profiles.json` обязаны совпасть с этим набором (проверка при загрузке).
ZODIAC_SIGN_KEYS: tuple[str, ...] = (
    "aries",
    "taurus",
    "gemini",
    "cancer",
    "leo",
    "virgo",
    "libra",
    "scorpio",
    "sagittarius",
    "capricorn",
    "aquarius",
    "pisces",
)
#: Повод поста рубрики (§18.5): `season` — день смены знака, `weekly` — «знак дня» по дням недели
#: из env, `manual` — кнопка в карточке знака в CRM.
ZODIAC_OCCASIONS: tuple[str, ...] = ("season", "weekly", "manual")
_SIGN_LIST = ", ".join(f"'{k}'" for k in ZODIAC_SIGN_KEYS)
SIGN_CHECK = f"sign IS NULL OR sign IN ({_SIGN_LIST})"
OCCASION_CHECK = "occasion IS NULL OR occasion IN ('season', 'weekly', 'manual')"
#: У шаблона текста повод бывает только `season` и только у вида `zodiac_look`.
TEMPLATE_OCCASION_CHECK = "occasion IS NULL OR (occasion = 'season' AND kind = 'zodiac_look')"
#: Один живой пост на знак: черновик, одобренный или уходящий; `failed` не живой (знак можно
#: собрать заново), `published` тоже (следующий пост знака будет позже по расписанию).
ZODIAC_LIVE_SIGN_WHERE = "kind = 'zodiac_look' AND status IN ('draft', 'approved', 'publishing')"
#: Один автоматический пост рубрики в день (идемпотентность крона); ручной не считается, а
#: `failed` день держит, как у образа дня.
ZODIAC_DAY_WHERE = (
    "kind = 'zodiac_look' AND occasion <> 'manual' AND status NOT IN ('rejected', 'expired')"
)


class AutopostTextTemplate(Base, IdCreatedMixin):
    __tablename__ = "autopost_text_templates"

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa_text("true"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    #: D-184: `season` — шаблон для поста в день смены знака (только у `zodiac_look`); NULL —
    #: шаблон «знака дня» и ручной сборки. Сезонный пост берёт сезонный шаблон, если он есть.
    occasion: Mapped[str | None] = mapped_column(String(8))

    __table_args__ = (
        CheckConstraint(_KIND_CHECK, name="ck_autopost_text_templates_kind"),
        CheckConstraint(TEMPLATE_OCCASION_CHECK, name="ck_autopost_text_templates_occasion"),
        Index("ix_autopost_text_templates_kind", "kind"),
    )


class AutopostCreativeTemplate(Base, IdCreatedMixin):
    __tablename__ = "autopost_creative_templates"

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    png_key: Mapped[str] = mapped_column(String(300), nullable=False)
    geometry: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    #: Числа вещей, под которые у шаблона есть раскладка (у сделки — `[1]`).
    layouts: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    #: sha256 подложки и JSON вместе: тот же `key` с другим содержимым — ошибка скрипта.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa_text("true"))

    __table_args__ = (CheckConstraint(_KIND_CHECK, name="ck_autopost_creative_templates_kind"),)


class PostLook(Base, IdCreatedMixin):
    __tablename__ = "post_looks"

    #: 10 символов base62 из `secrets` — угадать соседний образ перебором нельзя.
    public_id: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    #: День образа по Москве.
    for_date: Mapped[date] = mapped_column(Date, nullable=False)
    #: {"msk": 9, "kzn": 7, "spb": 8}; город без погоды — null.
    temps: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    #: [{"product_id": 1, "slot": "TOP"}] в порядке слоёв.
    members: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    #: D-184: ключ знака у образа рубрики (NULL у образа дня). Приложение по нему различает
    #: `client:post_look_open` образа дня и образа знака (этап 2 роадмапа).
    sign: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (CheckConstraint(SIGN_CHECK, name="ck_post_looks_sign"),)


class AutopostPost(Base, IdCreatedMixin):
    __tablename__ = "autopost_posts"

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    text_template_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("autopost_text_templates.id", ondelete="SET NULL")
    )
    creative_template_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("autopost_creative_templates.id", ondelete="SET NULL")
    )
    #: Итоговая подпись (HTML для Telegram); модератор может править.
    text: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: Значения плейсхолдеров на момент генерации (перегенерация и разбор). Без ПД по построению:
    #: реестр сделки не знает ни имён, ни названия вещи, ни района (тест белого списка).
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    #: Готовый креатив, публичный бакет `tgpost/posts/`.
    image_key: Mapped[str | None] = mapped_column(String(300))
    #: §15: своя картинка модератора (тот же префикс `tgpost/posts/`), которая уходит в канал
    #: ВМЕСТО собранного креатива. Собранный лежит под ней в `image_key`: «Вернуть собранный»
    #: обнуляет эту колонку без перерисовки. Действующий креатив поста: `custom_image_key or
    #: image_key` (`service.creative_key`). Перерисовки её не трогают.
    custom_image_key: Mapped[str | None] = mapped_column(String(300))
    #: Копия фото вещи Даром (`autopost-src/deals/`, приватный бакет): оригинал через 7 дней
    #: удаляет ретеншн, копия уходит с отказом, удалением аккаунта или через 7 дней без публикации.
    source_photo_key: Mapped[str | None] = mapped_column(String(300))
    post_look_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("post_looks.id", ondelete="SET NULL")
    )
    deal_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("deals.id", ondelete="SET NULL")
    )
    for_date: Mapped[date | None] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sa_text("1"))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tg_chat_id: Mapped[str | None] = mapped_column(String(64))
    tg_message_id: Mapped[int | None] = mapped_column(BigInteger)
    #: Причина ошибки, отклонения или просрочки (одна колонка на все концы).
    fail_reason: Mapped[str | None] = mapped_column(String(300))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sa_text("0"))
    decided_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    #: Внеочередной образ (§12.2): собран кнопкой модератора поверх образа дня. На него не
    #: распространяется «один образ на день», одобренный уходит сразу (без окна и паузы), не
    #: сгорает в конце дня, сделки его не ждут.
    out_of_turn: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    #: Пэкшоты вещей образа (§12.1), по вещи: {"<product_id>": {status, key, error, token,
    #: started_at, attempts}}. Нет ключа — пэкшота не было (`none`). `status`: pending | done |
    #: failed. `token` — метка запуска: задача воркера пишет итог, только если метка совпала
    #: (повтор по вещи перебивает зависший прежний прогон).
    packshots: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    #: §14.2: раскладка вещей на холсте — дельты модератора поверх автораскладки, как у
    #: `LookItem.layout_*`: {"auto": bool, "items": [{product_id, dx, dy, scale, deg, z}]}.
    #: NULL — руками не двигали, рисуется автораскладка (`services/autopost/scene.py`).
    layout: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    #: §14.4: собранная сцена без шапки шаблона (`tgpost/scenes/<post_id>.png`, публичный
    #: префикс) — для экрана «Образ из канала». Есть только у креатива из пэкшотов на холсте.
    scene_key: Mapped[str | None] = mapped_column(String(300))
    #: D-184: знак и повод поста рубрики (`zodiac_look`); у остальных видов NULL.
    sign: Mapped[str | None] = mapped_column(String(16))
    occasion: Mapped[str | None] = mapped_column(String(8))

    __table_args__ = (
        CheckConstraint(_KIND_CHECK, name="ck_autopost_posts_kind"),
        CheckConstraint(_STATUS_CHECK, name="ck_autopost_posts_status"),
        CheckConstraint(SIGN_CHECK, name="ck_autopost_posts_sign"),
        CheckConstraint(OCCASION_CHECK, name="ck_autopost_posts_occasion"),
        # D-184: один живой пост рубрики на знак и один автоматический в день.
        Index(
            "uq_autopost_posts_zodiac_live_sign",
            "sign",
            unique=True,
            postgresql_where=sa_text(ZODIAC_LIVE_SIGN_WHERE),
        ),
        Index(
            "uq_autopost_posts_zodiac_day",
            "for_date",
            unique=True,
            postgresql_where=sa_text(ZODIAC_DAY_WHERE),
        ),
        Index("ix_autopost_posts_sign", "sign", "id"),
        # Один живой образ на день: отклонённый или просроченный день освобождают;
        # внеочередные образы (§12.2) в счёт не идут.
        Index(
            "uq_autopost_posts_daily_look_day",
            "for_date",
            unique=True,
            postgresql_where=sa_text(DAILY_LOOK_DAY_WHERE),
        ),
        # Сделку не постим дважды — и отклонённую тоже.
        Index(
            "uq_autopost_posts_deal",
            "deal_id",
            unique=True,
            postgresql_where=sa_text("deal_id IS NOT NULL"),
        ),
        Index("ix_autopost_posts_status_kind", "status", "kind"),
    )
