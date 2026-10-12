#!/usr/bin/env python3
"""Разбор воронки за окно — таблица чисел под разведение гипотез (запрос владельца 2026-09-07).

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend):

    python scripts/funnel_dump.py            # окно 60 дней
    DAYS=30 python scripts/funnel_dump.py    # другое окно
    SEED=1 python scripts/funnel_dump.py     # включить посевные аккаунты в счёт

Если скрипт ещё не доехал деплоем — положить файлом и запустить так:

    PYTHONPATH=/app python /tmp/funnel_dump.py

ЧТО ИСКЛЮЧЕНО ИЗ СЧЁТА (печатается в шапке отчёта, чтобы цифра не выглядела «всей базой»):
по `activity.counted_where` (одно правило с CRM, D-183, шаг 3а) — учётки CRM, модераторы, свои
номера команды, демо-аккаунт ревью сторов и посевные (`users.is_seed`), если не задан SEED=1.
Исключение сквозное: человек не попадает ни в один счётчик, а сделка не считается, если
хоть одна её сторона исключена. Иначе «без нашего учёта» означало бы разное в разных строках.

ЧЕГО ЗДЕСЬ НЕТ, И ЭТО НАДО ЧИТАТЬ ДО ВЫВОДОВ:

* «Дошли до ленты» — это «сделал хотя бы один свайп», а не «открыл экран». Открытие экрана живёт
  в анонимном потоке аналитики, где `user_id` нет by design (D-60), — связать его с человеком
  нельзя в принципе.
* Свайпы влево считаются по счётчикам на вещи (`items.left_count` + `left_count_archived`), а не
  по таблице `swipe_lefts`: её крон чистит через 7 суток, и прямой счёт занизил бы окно в разы.
* «Свайпов вправо» = число живых закладок плюс те, что превратились в заявку. Снятые вручную
  закладки не восстановить — это нижняя граница.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Корень проекта — в путь поиска модулей руками: в образе проект скопирован папкой, а не
# установлен, и при запуске ФАЙЛОМ Python кладёт в sys.path[0] папку скрипта, а не /app.
# Без этих строк — `ModuleNotFoundError: No module named 'app'` при полностью живом контейнере
# (проверено на проде 2026-09-04; `cd /app` не помогает).
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: «Кого считаем» — одно правило на CRM и все скрипты (`app/services/activity.py`, D-183, шаг 3а):
#: без учёток CRM, модераторов, номеров команды, демо-аккаунта и (без SEED=1) посевных.
from app.services.activity import counted_ids_sql  # noqa: E402

#: Группировка размеров одежды под вопрос «42-44 / 46-48 / 50+». Обувь и детские ростовки в эти
#: корзины не ложатся и идут отдельной строкой — смешивать их значило бы получить число, которое
#: ни на что не отвечает.
_SIZE_BUCKETS = (
    ("42-44", ("APPAREL_42", "APPAREL_44")),
    ("46-48", ("APPAREL_46", "APPAREL_48")),
    ("50+", ("APPAREL_50", "APPAREL_52", "APPAREL_54", "APPAREL_56")),
    ("до 42", ("APPAREL_40",)),
)


def _resolve_url() -> str | None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            from app.core.config import get_settings

            url = get_settings().database_url
        except Exception:  # noqa: BLE001 — вне контейнера пакета app просто нет
            return None
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _row(label: str, value: object, note: str = "") -> None:
    tail = f"   {note}" if note else ""
    print(f"  {label:<46}{value!s:>8}{tail}")


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "—"


async def main() -> int:  # noqa: C901, PLR0912, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        print("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения", file=sys.stderr)
        return 2

    from sqlalchemy import func, select, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.deal import Deal
    from app.models.enums import DealStatus, ItemStatus, PointsTxType
    from app.models.favorite import Favorite
    from app.models.item import Item
    from app.models.points_transaction import PointsTransaction
    from app.models.user import User

    days = int(os.environ.get("DAYS", "60"))
    with_seed = os.environ.get("SEED") == "1"
    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as s:
        # ── кого считаем ──────────────────────────────────────────────────────────────────
        users = (await s.execute(select(User.id, User.created_at))).all()

        async def ids(sql: str) -> set[int]:
            return {int(x) for x in (await s.execute(text(sql))).scalars().all()}

        # Без посева решает `SEED`; всё остальное (учётки CRM, модераторы, команда, демо) — всегда.
        people_any_seed = await ids(counted_ids_sql(with_seed=True))
        known = await ids(counted_ids_sql(with_seed=with_seed))
        excluded_ids = {u.id for u in users} - people_any_seed
        seed_ids = people_any_seed - known
        new_in_window = {u.id for u in users if u.id in known and u.created_at >= since}

        print()
        print(f"ВОРОНКА ЗА {days} ДНЕЙ  ·  срез на {now:%d.%m.%Y %H:%M} UTC")
        print("=" * 78)
        print(
            "  исключены учётки CRM, модераторы, номера команды и демо-аккаунт — "
            f"найдено {len(excluded_ids)}"
        )
        seed_note = "ВКЛЮЧЕНЫ (SEED=1)" if with_seed else f"исключены, {len(seed_ids)}"
        print(f"  посевные аккаунты: {seed_note}")
        print(f"  в счёте людей: {len(known)}")

        def _mine(col: object) -> object:
            return col.in_(known)  # type: ignore[attr-defined]

        # ── ЛЮДИ ──────────────────────────────────────────────────────────────────────────
        # «Дошёл до ленты» = сделал хотя бы один свайп в окне. Левые свайпы живут 7 суток, поэтому
        # берём объединение: закладка (вправо) ИЛИ строка левого свайпа, какая уцелела.
        from app.models.swipe_left import SwipeLeft

        swiped = set(
            (
                await s.execute(
                    select(Favorite.user_id).where(
                        _mine(Favorite.user_id), Favorite.created_at >= since
                    )
                )
            )
            .scalars()
            .all()
        ) | set(
            (
                await s.execute(
                    select(SwipeLeft.user_id).where(
                        _mine(SwipeLeft.user_id), SwipeLeft.created_at >= since
                    )
                )
            )
            .scalars()
            .all()
        )
        posted = set(
            (
                await s.execute(
                    select(Item.owner_id).where(_mine(Item.owner_id), Item.created_at >= since)
                )
            )
            .scalars()
            .all()
        )
        took = set(
            (
                await s.execute(
                    select(Deal.receiver_id).where(
                        _mine(Deal.receiver_id),
                        _mine(Deal.giver_id),
                        Deal.status == DealStatus.COMPLETED,
                        Deal.created_at >= since,
                    )
                )
            )
            .scalars()
            .all()
        )

        # «Больше одного дня» — по датам ЛЮБОЙ активности, оставляющей строку с автором.
        active_days: dict[int, set[str]] = {}
        for table, col in (
            (Item, Item.owner_id),
            (Favorite, Favorite.user_id),
            (SwipeLeft, SwipeLeft.user_id),
        ):
            for uid, created in (
                await s.execute(
                    select(col, table.created_at).where(_mine(col), table.created_at >= since)
                )
            ).all():
                active_days.setdefault(int(uid), set()).add(created.strftime("%Y-%m-%d"))
        for uid_g, uid_r, created in (
            await s.execute(
                select(Deal.giver_id, Deal.receiver_id, Deal.created_at).where(
                    Deal.created_at >= since
                )
            )
        ).all():
            for uid in (uid_g, uid_r):
                if uid in known:
                    active_days.setdefault(int(uid), set()).add(created.strftime("%Y-%m-%d"))
        multi_day = sum(1 for d in active_days.values() if len(d) > 1)

        print()
        print("ЛЮДИ")
        _row("зарегистрировано за окно", len(new_in_window))
        _row("всего в базе (за всё время)", len(known))
        _row("дошли до ленты (хотя бы один свайп)", len(swiped), _pct(len(swiped), len(known)))
        _row("выложили хотя бы одну вещь", len(posted), _pct(len(posted), len(known)))
        _row("забрали хотя бы одну вещь", len(took), _pct(len(took), len(known)))
        _row("заходили больше одного дня", multi_day, _pct(multi_day, len(known)))

        # ── ЛЕНТА ─────────────────────────────────────────────────────────────────────────
        # Влево — по счётчикам вещи: таблица swipe_lefts чистится через 7 суток.
        lefts = int(
            (
                await s.execute(
                    select(func.coalesce(func.sum(Item.left_count + Item.left_count_archived), 0))
                )
            ).scalar()
            or 0
        )
        rights = int(
            (
                await s.execute(
                    select(func.count()).where(
                        _mine(Favorite.user_id), Favorite.created_at >= since
                    )
                )
            ).scalar()
            or 0
        )
        items_with_right = int(
            (
                await s.execute(
                    select(func.count(func.distinct(Favorite.item_id))).where(
                        _mine(Favorite.user_id), Favorite.created_at >= since
                    )
                )
            ).scalar()
            or 0
        )
        from app.models.analytics_event import AnalyticsEvent

        exhausted = int(
            (
                await s.execute(
                    select(func.count()).where(
                        AnalyticsEvent.event_type == "client:deck_exhausted",
                        AnalyticsEvent.created_at >= since,
                    )
                )
            ).scalar()
            or 0
        )

        print()
        print("ЛЕНТА")
        _row("свайпов влево (счётчики вещей, все время)", lefts)
        _row("свайпов вправо за окно (живые закладки)", rights, "нижняя граница: снятые не видны")
        _row("разных вещей с хотя бы одним «вправо»", items_with_right)
        _row("лента кончилась (deck_exhausted)", exhausted, "событий, не людей")

        # ── ВЕЩИ ──────────────────────────────────────────────────────────────────────────
        by_status = Counter(
            {
                str(st): int(n)
                for st, n in (
                    await s.execute(
                        select(Item.status, func.count())
                        .where(_mine(Item.owner_id), Item.created_at >= since)
                        .group_by(Item.status)
                    )
                ).all()
            }
        )
        posted_total = sum(by_status.values())
        active_now = int(
            (
                await s.execute(
                    select(func.count()).where(
                        _mine(Item.owner_id), Item.status == ItemStatus.ACTIVE
                    )
                )
            ).scalar()
            or 0
        )
        stale = int(
            (
                await s.execute(
                    select(func.count()).where(
                        _mine(Item.owner_id),
                        Item.status == ItemStatus.ACTIVE,
                        Item.activated_at.is_not(None),
                        Item.activated_at < now - timedelta(days=14),
                    )
                )
            ).scalar()
            or 0
        )
        sizes = Counter(
            {
                str(sz): int(n)
                for sz, n in (
                    await s.execute(
                        select(Item.size, func.count())
                        .where(_mine(Item.owner_id), Item.created_at >= since)
                        .group_by(Item.size)
                    )
                ).all()
                if sz is not None
            }
        )

        print()
        print("ВЕЩИ")
        _row("выложено за окно (все статусы)", posted_total)
        _row("из них активны сейчас", by_status.get(str(ItemStatus.ACTIVE), 0))
        _row("активных сейчас всего (за всё время)", active_now)
        _row("передано (HANDED_OVER)", by_status.get(str(ItemStatus.HANDED_OVER), 0))
        _row("висит активной дольше двух недель", stale)
        st_line = ", ".join(f"{k.split('.')[-1]}={v}" for k, v in by_status.most_common())
        print("  по статусам:", st_line)
        print("  размеры (одежда):")
        shown = 0
        for label, codes in _SIZE_BUCKETS:
            n = sum(v for k, v in sizes.items() if k.split(".")[-1] in codes)
            shown += n
            _row(f"    {label}", n)
        other = sum(sizes.values()) - shown
        _row("    обувь / детские / прочее", other)
        _row("    без размера", posted_total - sum(sizes.values()))

        # ── СДЕЛКИ ────────────────────────────────────────────────────────────────────────
        deal_rows = (
            await s.execute(
                select(
                    Deal.id,
                    Deal.giver_id,
                    Deal.receiver_id,
                    Deal.status,
                    Deal.item_id,
                    Deal.created_at,
                    func.coalesce(
                        Deal.settled_at,
                        Deal.receiver_confirmed_at,
                        Deal.giver_confirmed_at,
                        Deal.accepted_at,
                        Deal.created_at,
                    ).label("done_at"),
                ).where(Deal.created_at >= since)
            )
        ).all()
        ours = [d for d in deal_rows if d.giver_id in known and d.receiver_id in known]
        started = len(ours)
        completed = [d for d in ours if d.status == DealStatus.COMPLETED]
        by_deal_status = Counter(str(d.status).split(".")[-1] for d in ours)

        # Время от «вправо» до передачи: закладка того же человека на ту же вещь.
        fav_at = {
            (int(uid), int(iid)): created
            for uid, iid, created in (
                await s.execute(select(Favorite.user_id, Favorite.item_id, Favorite.created_at))
            ).all()
        }
        spans = [
            (d.done_at - fav_at[(d.receiver_id, d.item_id)]).total_seconds() / 3600
            for d in completed
            if (d.receiver_id, d.item_id) in fav_at
            and d.done_at > fav_at[(d.receiver_id, d.item_id)]
        ]

        fav_total = int(
            (
                await s.execute(
                    select(func.count()).where(
                        _mine(Favorite.user_id), Favorite.created_at >= since
                    )
                )
            ).scalar()
            or 0
        )
        fav_with_deal = {(int(d.receiver_id), int(d.item_id)) for d in ours}
        fav_pairs = {
            (int(uid), int(iid))
            for uid, iid in (
                await s.execute(
                    select(Favorite.user_id, Favorite.item_id).where(
                        _mine(Favorite.user_id), Favorite.created_at >= since
                    )
                )
            ).all()
        }
        fav_no_deal = len(fav_pairs - fav_with_deal)

        print()
        print("СДЕЛКИ")
        _row("начато за окно", started)
        _row("завершено (передано)", len(completed), _pct(len(completed), started))
        print("  по статусам:", ", ".join(f"{k}={v}" for k, v in by_deal_status.most_common()))
        _row("избранного не стало заявкой", fav_no_deal, f"из {fav_total}")
        if spans:
            spans.sort()
            med = spans[len(spans) // 2]
            _row("от «вправо» до передачи, медиана ч", f"{med:.1f}", f"n={len(spans)}")
            _row("от «вправо» до передачи, среднее ч", f"{sum(spans) / len(spans):.1f}")
        else:
            _row("от «вправо» до передачи", "—", "нет завершённых с закладкой")

        # Кто чаще отдающая, кто берущая — по людям с двумя и более сделками.
        sides: dict[int, list[int]] = {}
        for d in completed:
            sides.setdefault(int(d.giver_id), [0, 0])[0] += 1
            sides.setdefault(int(d.receiver_id), [0, 0])[1] += 1
        top = sorted(sides.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:10]
        if top:
            print("  роли в завершённых сделках (топ-10):")
            for uid, (gave, gotten) in top:
                _row(f"    user {uid}", f"{gave} отдал / {gotten} забрал")

        # ── БАЛЛЫ ─────────────────────────────────────────────────────────────────────────
        pts = {
            str(t).split(".")[-1]: int(v or 0)
            for t, v in (
                await s.execute(
                    select(PointsTransaction.type, func.sum(PointsTransaction.amount))
                    .where(_mine(PointsTransaction.user_id))
                    .group_by(PointsTransaction.type)
                )
            ).all()
        }
        issued = pts.get(str(PointsTxType.SIGNUP_BONUS).split(".")[-1], 0) + pts.get(
            str(PointsTxType.CREDIT).split(".")[-1], 0
        )
        held = -pts.get(str(PointsTxType.HOLD).split(".")[-1], 0)
        released = pts.get(str(PointsTxType.RELEASE).split(".")[-1], 0)
        spent = held - released

        print()
        print("БАЛЛЫ (за всё время, начисления не режутся окном)")
        _row("начислено (бонус + за отданное)", issued)
        _row("списано безвозвратно (передачи)", spent)
        _row("сейчас заморожено в живых холдах", "—", "считается на лету, см. points_service")
        print("  по типам:", ", ".join(f"{k}={v}" for k, v in sorted(pts.items())))
        print()
        print("=" * 78)

    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
