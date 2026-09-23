"""ShopOutIntent — намерение: человек ушёл из карточки на сайт магазина (D-0.49, фаза B,
21-feed-personalisation §3а.1).

Самый сильный сигнал вкуса в ленте магазинов (+4 в ночной лесенке, глубже гардероба +2 и
сердца +1): сердце — бесплатная закладка, а уход в магазин — уже шаг к покупке. Подтверждения
покупки от партнёра у нас нет, поэтому это именно намерение, и вес его ниже завершённой сделки
Даром (+6).

Почему ОТДЕЛЬНАЯ таблица, а не колонка `user_id` в `shop_out_clicks`. Журнал уходов живёт по D-60:
в нём только `subid` — хэш сессии, тот же, что подставлен в партнёрскую ссылку, и по нему идёт
сверка с кабинетом сети. `user_id` и `subid` не должны встречаться ни в одной строке и ни в одном
логе (юрист §5 п.4) — иначе партнёрская цепочка становится обратимой до человека. Здесь наоборот:
есть `user_id` и НЕТ `subid`, и это запирается тестом (`test_shop_intents_d60.py`).

`category_key` — снимок атомика на момент ухода, а не FK: карточку могут перемапить или снять
(`product_id` уходит в NULL), а вкус по категории должен пережить чистку каталога. `store_id`
тоже остаётся при снятии карточки (SET NULL только на товар) — из него считается вкус по магазину.

Хранение (юрист §5 п.2): 120 дней (`shop_intent_retention_days`, проход `purge_shop_out_intents`),
при удалении аккаунта — сразу (`account_service.delete_account`; CASCADE не сработает, удаление
мягкое), при включении выключателя `users.shop_personalization_opt_out` — сразу
(`shop_personalization.set_opt_out`), а пока он включён — не пишется вовсе (`api/shop.py::out`).
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class ShopOutIntent(Base, IdCreatedMixin):
    __tablename__ = "shop_out_intents"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # SET NULL, а не CASCADE: намерение переживает снятие карточки — категория и магазин у него
    # свои. Индекс нужен самой базе: без него SET NULL при удалении товара сканирует таблицу.
    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_products.id", ondelete="SET NULL"), index=True
    )
    store_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shop_stores.id", ondelete="SET NULL")
    )
    # Снимок `shop_products.category_key` в момент ухода (без FK — см. докстринг модуля).
    category_key: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (
        # Ночной пересчёт читает «намерения человека за окно», ретеншн — «старше N дней» по
        # хвосту того же индекса; отдельный индекс на `user_id` не нужен — ведущая колонка
        # покрывает и чистку при удалении аккаунта, и выключатель.
        Index("ix_shop_out_intents_user_created", "user_id", "created_at"),
    )
