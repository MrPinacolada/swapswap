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
  строки результатов уходят CASCADE'ом вместе с аккаунтом.

`user_id` SET NULL: удаление аккаунта не должно стирать историю расхода — деньги уже потрачены.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

#: Один «показ» на образ дня — см. докстринг модуля и `api/wardrobe.py` (`daily_revealed`).
DAILY_LOOK_REVEALED_INDEX = "uq_feature_usage_daily_look_revealed_ref"


class FeatureUsage(Base, IdCreatedMixin):
    __tablename__ = "feature_usage"

    feature: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    ref_id: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        Index("ix_feature_usage_feature_created", "feature", "created_at"),
        Index(
            DAILY_LOOK_REVEALED_INDEX,
            "feature",
            "ref_id",
            unique=True,
            postgresql_where=text("feature = 'daily_look_revealed'"),
        ),
    )
