"""Выключатель персонализации ленты магазинов (D-0.49, юрист §5 п.3 в 21-feed-personalisation).

Одно место, которое знает, что значит `users.shop_personalization_opt_out = true`:

- **чтение** — `is_opted_out()` спрашивают лента (`shop_service.feed`: не читать вкус, магазин,
  сессию и профиль; ε-подмес остаётся, он про случайность, а не про человека), роутер ухода
  (`api/shop.py::out`: не писать намерение) и сессионный бамп
  (`shop_service.session_bump_for_product`: не трогать `feed:sess:{uid}`); ночной пересчёт
  исключает такого человека из лесенок магазинов (`feed_signals._shop_scope_subq`);
- **запись** — `set_opt_out()` ставит флаг и, при включении, СТИРАЕТ накопленное: юрист требовал
  «перестаёт писать и стирает», декоративный тумблер не годится. Что именно стирается — в
  докстринге `set_opt_out`.

Профиль Даром живёт своим основанием (D-127) и отстраивается ночью из своих сигналов; здесь его
не вычитают из общего числа, а сносят вместе с остальным — честнее и проще.
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.shop_out_intent import ShopOutIntent
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_store_taste import UserStoreTaste


async def is_opted_out(session: AsyncSession, *, user_id: int) -> bool:
    """True — ленту магазинов под человека не подстраиваем. Неизвестный id читается как
    «не отказывался»: лента и так отдаст ему только скидку и свежесть за отсутствием вкуса."""
    return bool(
        await session.scalar(select(User.shop_personalization_opt_out).where(User.id == user_id))
    )


async def set_opt_out(session: AsyncSession, user: User, value: bool) -> None:
    """Поставить/снять выключатель. Включение стирает накопленное в той же транзакции:

    - `user_category_taste` — общий профиль вкуса (Даром отстроит своё следующей ночью);
    - `shop_out_intents` — сырые намерения (фаза B): без них ночному пересчёту нечего
      восстанавливать, а «перестаёт писать» без «стирает написанное» юриста не устраивало;
    - `user_store_taste` — вкус по магазину (фаза B): агрегат того же сырья.

    Идемпотентно: повторное включение стирает ещё раз (ничего), снятие ничего не восстанавливает —
    профиль отрастёт из новых действий."""
    user.shop_personalization_opt_out = value
    if value:
        await session.execute(delete(UserCategoryTaste).where(UserCategoryTaste.user_id == user.id))
        await session.execute(delete(ShopOutIntent).where(ShopOutIntent.user_id == user.id))
        await session.execute(delete(UserStoreTaste).where(UserStoreTaste.user_id == user.id))
