"""FeatureUsage — append-only журнал платных вызовов по фичам (D-138 (draft)).

Зачем отдельный журнал, если есть боевые таблицы: строки образов дня живут 14 дней
(`daily_look_service._prune`), у ручной примерки нет даты прогона, а `moderation_meta.usage`
копится по вещи кумулятивно. Помесячная сетка «Фичи» по ним не строится — а по этому журналу
строится, потому что он ничего не перезаписывает и не чистится.

Значения `feature`:
- `vision_detect` — вызов дешёвой модели из `POST /vision/detect` (calls=1);
- `tryon_look` / `daily_look` — цепочка fashn из воркера, `calls` = сколько вызовов провайдера
  реально сделано, `ref_id` = id образа;
- `daily_look_revealed` — человек открыл полноэкранный показ образа дня (calls=0, `ref_id` = id
  образа). Пара «daily_look без daily_look_revealed на тот же ref_id» и есть «рендер впустую».
  Один показ на образ — partial unique index (`uq_feature_usage_daily_look_revealed_ref`):
  два параллельных POST дают одну строку (`ON CONFLICT DO NOTHING`), а не две;
- `wardrobe_add` — оплаченный пэкшот fashn из воркера вырезки (calls=1, `ref_id` = id вещи
  гардероба). Пишется в момент, когда провайдер вернул кадр: `wardrobe_items` физически
  удаляются и человеком, и ретеншном, и расход за прошлый месяц худел бы задним числом;
- `wardrobe_add_shop` — тот же пэкшот, но на кадре ТОВАРА МАГАЗИНА (22.09). Отдельное значение,
  а не флаг рядом: разложить расход задним числом нечем — вещь удаляют, и `ref_id` после этого
  ни на что не указывает. В сетке «Фичи» оба значения складываются в строку «Вещь в гардероб»,
  а `wardrobe_add_shop` показывается её разрезом (`FEATURE_SUBS` в `money_monthly`): каталог
  чужой, и владелец должен видеть, сколько платит за чужой ассортимент;
- `tryon_feed` — примерка из ленты (calls=1, `ref_id` = id `tryon_results`), по той же причине:
  строки результатов уходят CASCADE'ом вместе с аккаунтом;
- `autopost_packshot` — оплаченный fashn-пэкшот вещи образа дня для Telegram-канала (без
  человека, `ref_id` = id поста; §12.1 спеки tg-autopost);
- `autopost_stylist` — вызов Opus, собравшего образ дня (без человека, `ref_id` = id поста;
  §13.5). Цена — не «за раз», а по токенам: `input_tokens` / `output_tokens` ниже заполнены у
  неё и у `autopost_gpt_image`, у остальных NULL. Строка пишется, когда провайдер ответил и
  счёт выставлен — в том числе если ответ не прошёл проверку и образ собрался по правилам;
- `autopost_gpt_image` — картинка образа дня от OpenAI `gpt-image-1` (без человека, `ref_id` =
  id поста; §16.2, D-180). Токены входа/выхода из `usage` ответа (NULL, если провайдер их не
  дал — тогда «Деньги» берут оценку по качеству). Строка пишется по факту ответа 200, даже
  если картинка не прошла проверку или опоздала (метка запуска сменилась): счёт выставлен;
- Нить (волна 4, `18-wave4-spec.md` 1.4): `stylist_route` / `stylist_write` / `stylist_memory` /
  `stylist_photo` — каждый вызов провайдера (строка до вызова, токены и стоимость — после;
  `ref_id` = id ответа), это расход для «Денег». `stylist_answer` — живой ответ, засчитанный в
  лимит тарифа (calls=0, `ref_id` = id ответа, один раз — partial unique index
  `uq_feature_usage_stylist_answer_ref`). Лимит считается по этим строкам, а не по треду: «Очистить
  переписку» стирает тред, но не возвращает потраченные ответы.

`user_id` SET NULL: удаление аккаунта не должно стирать историю расхода — деньги уже потрачены.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

#: Один «показ» на образ дня — см. докстринг модуля и `api/wardrobe.py` (`daily_revealed`).
DAILY_LOOK_REVEALED_INDEX = "uq_feature_usage_daily_look_revealed_ref"
#: Один живой ответ Нити в лимите — см. докстринг модуля (волна 4, m15).
STYLIST_ANSWER_INDEX = "uq_feature_usage_stylist_answer_ref"
#: Одна засчитанная сборка коллажа в лимите (волна 5, m16): `mood_build`, calls=0, `ref_id` = id
#: сборки. Лимит считается по этим строкам, а не по `mood_builds`: «Сбросить» их не возвращает.
MOOD_BUILD_INDEX = "uq_feature_usage_mood_build_ref"


class FeatureUsage(Base, IdCreatedMixin):
    __tablename__ = "feature_usage"

    feature: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    #: Факт токенов вызова (`autopost_stylist`, `autopost_gpt_image`); NULL — «за раз» или оценка.
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    # ── SWAP 2.0, волна 0 (m3; спека §2.1–§2.3): честный учёт и бюджеты тарифов ──
    # Строка на КАЖДЫЙ вызов провайдера, до вызова. NULL у старых строк (до волны 0).
    provider: Mapped[str | None] = mapped_column(String(16))  # fashn | anthropic | openai
    model: Mapped[str | None] = mapped_column(String(48))
    #: Кредиты fashn по режиму (fast 1, balanced 2, quality 3); 0 у старых строк — деньги
    #: считают их по режиму (`money.py`).
    credits: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    #: Часть бюджета: look | new_item | tryon | tryon_sign | video | onboarding | stylist | mood |
    #: packshot.
    part: Mapped[str | None] = mapped_column(String(16))
    #: Период бюджета: дата начала периода подписки (ISO) или `life` / `reg+30d` / `reg+90d`.
    period_key: Mapped[str | None] = mapped_column(String(10))
    #: Тариф в момент вызова (free | basic | pro): `period_key` его не выдаёт.
    plan: Mapped[str | None] = mapped_column(String(8))
    #: Чем оплачен: budget | d55 | free | promo. Пересборка бюджета суммирует только `budget`.
    funding: Mapped[str | None] = mapped_column(String(8))
    cost_usd_micro: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        Index("ix_feature_usage_feature_created", "feature", "created_at"),
        # Пересборка бюджета из Postgres по (человек, период, часть); частичный — старые строки
        # без периода в него не входят.
        Index(
            "ix_feature_usage_user_period_part",
            "user_id",
            "period_key",
            "part",
            postgresql_where=text("period_key IS NOT NULL"),
        ),
        Index(
            DAILY_LOOK_REVEALED_INDEX,
            "feature",
            "ref_id",
            unique=True,
            postgresql_where=text("feature = 'daily_look_revealed'"),
        ),
        Index(
            STYLIST_ANSWER_INDEX,
            "feature",
            "ref_id",
            unique=True,
            postgresql_where=text("feature = 'stylist_answer'"),
        ),
        Index(
            MOOD_BUILD_INDEX,
            "feature",
            "ref_id",
            unique=True,
            postgresql_where=text("feature = 'mood_build'"),
        ),
    )
