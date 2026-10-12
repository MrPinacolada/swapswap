#!/usr/bin/env python3
# ruff: noqa: S608 — SQL собирается из констант модуля (предикат «кого считаем»), ввода извне нет.
"""Снимок трекшна для документации (запрос владельца 2026-09-29: доки к факту и трекшену).

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend):

    python scripts/traction_dump.py            # всё время + окна 7/30 дней
    SEED=1 python scripts/traction_dump.py     # включить посевные аккаунты в счёт людей

Если скрипт ещё не доехал деплоем — положить файлом и запустить так:

    PYTHONPATH=/app python /tmp/traction_dump.py

Только чтение: транзакция открывается `READ ONLY`, запись база отобьёт сама.

КОГО СЧИТАЕМ — `activity.counted_where`, одно правило с CRM и остальными скриптами (D-183, шаг 3а):
из людей вычтены учётки CRM (`admin:%`, D-138), модераторы, свои номера команды, демо-аккаунт
ревью сторов и посевные аккаунты (`is_seed`, D-86), если не задан SEED=1. Удалённые аккаунты
(`deleted_at`) показаны отдельной строкой и в «живые» не входят.

ЧЕГО ЗДЕСЬ НЕТ, И ЭТО НАДО ЧИТАТЬ ДО ВЫВОДОВ:

* «Активные» — по `users.last_app_seen_on` (D-161): дату ставит пакет клиентской аналитики, то
  есть только сборки, которые его шлют. Это нижняя граница, не DAU из кабинета стора.
* Уходы в магазин (`shop_out_clicks`) — без человека by design (там только subid). Людей,
  уходивших в магазин, даёт `shop_out_intents`: время огрублено до суток, строки живут 120 дней.
* Сессии Shop из `analytics_events` посев не вычитают: у Shop-событий нет user_id (D-60).
* Решения по карточкам Shop (`shop_interactions`) пишутся только при `FEED_SIGNALS_ENABLED`.
* Выручки партнёров нет: статистика Admitad в базу не импортируется.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

# Корень проекта — в путь поиска модулей руками (см. тот же блок в funnel_dump.py).
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: «Кого считаем» — одно правило на CRM и все скрипты (`app/services/activity.py`, D-183, шаг 3а).
from app.services.activity import counted_where, excluded_phones  # noqa: E402

WEEKS = 10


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
    print(f"  {label:<46}{value!s:>10}{tail}")


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "—"


def _head(title: str) -> None:
    print()
    print(title)
    print("-" * 78)


async def main() -> int:  # noqa: C901, PLR0912, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        print("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения", file=sys.stderr)
        return 2

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    with_seed = os.environ.get("SEED") == "1"
    # Номера команды и демо-аккаунта — для строки «вычтены»; сам предикат — `counted_where`.
    phones = ", ".join(f"'{p}'" for p in excluded_phones())
    # Предикат «человек в счёте» на alias `u` (и `g` у отдающей в сделках) — `activity`.
    counted = counted_where(with_seed=with_seed)
    counted_giver = counted_where(with_seed=with_seed, alias="g")
    live = f"{counted} AND u.deleted_at IS NULL"
    now = datetime.now(UTC)

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.execute(text("SET TRANSACTION READ ONLY"))

        async def one(sql: str) -> object:
            return (await conn.execute(text(sql))).one()

        async def rows(sql: str) -> list[object]:
            return list((await conn.execute(text(sql))).all())

        print()
        print(f"ТРЕКШН SWAP  ·  срез на {now:%d.%m.%Y %H:%M} UTC")
        print("=" * 78)
        excl = await one(
            "SELECT count(*) FILTER (WHERE u.phone LIKE 'admin:%') AS crm, "
            "count(*) FILTER (WHERE u.is_moderator AND u.phone NOT LIKE 'admin:%') AS mods, "
            f"count(*) FILTER (WHERE u.phone IN ({phones})) AS own, "
            "count(*) FILTER (WHERE u.is_seed) AS seed FROM users u"
        )
        print(
            f"  вычтены: учётки CRM {excl.crm}, модераторы {excl.mods}, "
            f"номера команды и демо {excl.own}"
        )
        print(f"  посевные: {'ВКЛЮЧЕНЫ (SEED=1)' if with_seed else f'вычтены, {excl.seed}'}")

        # ── ЛЮДИ ──────────────────────────────────────────────────────────────────────────
        _head("ЛЮДИ")
        tot = await one(
            "SELECT count(*) FILTER (WHERE u.deleted_at IS NULL) AS alive, "
            "count(*) FILTER (WHERE u.deleted_at IS NOT NULL) AS deleted, "
            "min(u.created_at) AS first_at "
            f"FROM users u WHERE {counted}"
        )
        _row("аккаунтов живых", tot.alive)
        _row("аккаунтов удалённых", tot.deleted)
        _row("первая регистрация", f"{tot.first_at:%d.%m.%Y}" if tot.first_at else "—")
        act = await one(
            "SELECT "
            "count(*) FILTER (WHERE u.last_app_seen_on >= current_date) AS d1, "
            "count(*) FILTER (WHERE u.last_app_seen_on >= current_date - 6) AS d7, "
            "count(*) FILTER (WHERE u.last_app_seen_on >= current_date - 29) AS d30, "
            "count(*) FILTER (WHERE u.last_app_seen_on IS NOT NULL) AS ever "
            f"FROM users u WHERE {live}"
        )
        _row("открывали приложение сегодня", act.d1, "по last_app_seen_on, нижняя граница")
        _row("... за 7 дней", act.d7)
        _row("... за 30 дней", act.d30)
        _row("... хоть раз с D-161", act.ever)

        print()
        print("  новые по месяцам (МСК):")
        for r in await rows(
            "SELECT to_char(date_trunc('month', u.created_at AT TIME ZONE 'Europe/Moscow'), "
            "'YYYY-MM') AS m, count(*) AS n "
            f"FROM users u WHERE {counted} GROUP BY 1 ORDER BY 1"
        ):
            _row(f"  {r.m}", r.n)
        print(f"  новые по неделям, последние {WEEKS} (МСК, понедельник):")
        for r in await rows(
            "SELECT to_char(date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow'), "
            "'DD.MM') AS w, count(*) AS n "
            f"FROM users u WHERE {counted} "
            f"AND u.created_at >= date_trunc('week', now()) - interval '{WEEKS - 1} weeks' "
            "GROUP BY date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow'), 1 "
            "ORDER BY date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow')"
        ):
            _row(f"  с {r.w}", r.n)

        print()
        print("  платформа последнего входа (живые):")
        for r in await rows(
            "SELECT coalesce(u.last_platform, '— неизвестно') AS p, count(*) AS n "
            f"FROM users u WHERE {live} GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.p}", r.n, _pct(r.n, tot.alive))
        print("  версия сборки (живые, открывали за 30 дней):")
        for r in await rows(
            "SELECT coalesce(u.last_app_version, '— неизвестно') AS v, count(*) AS n "
            f"FROM users u WHERE {live} AND u.last_app_seen_on >= current_date - 29 "
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 8"
        ):
            _row(f"  {r.v}", r.n)
        print("  город (живые, топ-10):")
        for r in await rows(
            "SELECT coalesce(u.city, '— не указан') AS c, count(*) AS n "
            f"FROM users u WHERE {live} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
        ):
            _row(f"  {r.c}", r.n, _pct(r.n, tot.alive))
        print("  стартовая лента (feed_position, живые):")
        for r in await rows(
            f"SELECT u.feed_position AS p, count(*) AS n FROM users u WHERE {live} "
            "GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.p}", r.n, _pct(r.n, tot.alive))
        # Колонка у всех строк родилась как `free` и меняется только когда человек открыл
        # приложение с Shop: доля по всем живым меряет спящие аккаунты, а не стартовую ленту.
        # Поэтому те же позиции — по открывавшим, по новым и по прошедшим онбординг v2 (в его
        # конце клиент сам ставит `main`, `OnboardingV2Screen.finish`).
        print("  ... у открывавших за 7 дней:")
        for r in await rows(
            f"SELECT u.feed_position AS p, count(*) AS n FROM users u WHERE {live} "
            "AND u.last_app_seen_on >= current_date - 6 GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.p}", r.n, _pct(r.n, act.d7))
        ob = await one(
            "SELECT count(*) FILTER (WHERE u.onboarding_version >= 2) AS done, "
            "count(*) FILTER (WHERE u.onboarding_version >= 2 AND u.feed_position = 'free') "
            "AS back "
            f"FROM users u WHERE {live}"
        )
        _row("прошли онбординг v2 (живые)", ob.done, "в конце клиент ставит ленту Shop")
        _row("... из них сейчас стоят на free", ob.back, "ушли в Даром сами или запись не дошла")
        fresh = await one(
            "SELECT count(*) AS n, "
            "count(*) FILTER (WHERE u.feed_position <> 'free') AS pos, "
            "count(*) FILTER (WHERE EXISTS "
            "(SELECT 1 FROM shop_interactions x WHERE x.user_id = u.id)) AS shop "
            f"FROM users u WHERE {live} AND u.created_at >= now() - interval '7 days'"
        )
        _row("новых за 7 дней (живые)", fresh.n)
        _row("... стоят на Shop или Kids", fresh.pos, _pct(fresh.pos, fresh.n))
        _row("... свайпали Shop", fresh.shop, _pct(fresh.shop, fresh.n))

        # «Размечен» = хоть одна acq_* не пуста, а не `acq_source IS NOT NULL`: Директ размечает
        # кампании без utm_source (тот же критерий, что `acquisition_service.attributed_filter`).
        attributed = (
            "(u.acq_source IS NOT NULL OR u.acq_medium IS NOT NULL OR u.acq_campaign IS NOT NULL "
            "OR u.acq_content IS NOT NULL OR u.acq_term IS NOT NULL)"
        )
        print("  откуда пришли (acq_source, живые, топ-8):")
        for r in await rows(
            "SELECT coalesce(u.acq_source, "
            f"CASE WHEN {attributed} THEN '— метки есть, source пуст' ELSE '— не размечено' END"
            ") AS s, count(*) AS n "
            f"FROM users u WHERE {live} GROUP BY 1 ORDER BY 2 DESC LIMIT 8"
        ):
            _row(f"  {r.s}", r.n, _pct(r.n, tot.alive))
        print(f"  размечено по неделям регистрации, последние {WEEKS} (хоть одна acq_*):")
        for r in await rows(
            "SELECT to_char(date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow'), "
            f"'DD.MM') AS w, count(*) AS n, count(*) FILTER (WHERE {attributed}) AS a "
            f"FROM users u WHERE {counted} "
            f"AND u.created_at >= date_trunc('week', now()) - interval '{WEEKS - 1} weeks' "
            "GROUP BY date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow'), 1 "
            "ORDER BY date_trunc('week', u.created_at AT TIME ZONE 'Europe/Moscow')"
        ):
            _row(f"  с {r.w}", f"{r.a}/{r.n}", _pct(r.a, r.n))
        tok = await rows(
            "SELECT t.platform AS p, count(DISTINCT t.user_id) AS n "
            f"FROM device_tokens t JOIN users u ON u.id = t.user_id WHERE {live} "
            "GROUP BY 1 ORDER BY 2 DESC"
        )
        print("  с токеном пушей (люди):")
        for r in tok:
            _row(f"  {r.p}", r.n)
        # Знаменатель «все живые» включает тех, кто не открывал приложение месяцами. Вернуть
        # пушем можно только тех, кто недавно был, поэтому доля считается по ним.
        tok_act = await one(
            "SELECT count(*) FILTER (WHERE u.last_app_seen_on >= current_date - 6) AS d7, "
            "count(*) FILTER (WHERE u.last_app_seen_on >= current_date - 29) AS d30 "
            f"FROM users u WHERE {live} "
            "AND EXISTS (SELECT 1 FROM device_tokens t WHERE t.user_id = u.id)"
        )
        _row("  среди открывавших за 7 дней", tok_act.d7, _pct(tok_act.d7, act.d7))
        _row("  среди открывавших за 30 дней", tok_act.d30, _pct(tok_act.d30, act.d30))

        # ── SHOP ──────────────────────────────────────────────────────────────────────────
        _head("SWAP SHOP")
        stores = await rows(
            "SELECT s.name, s.connector_key, s.enabled, s.ready_for_feed, s.placement, "
            "s.last_sync_at, "
            "count(p.id) FILTER (WHERE p.status = 'ACTIVE' AND p.available) AS active, "
            "count(p.id) FILTER (WHERE p.status = 'UNMAPPED') AS unmapped, "
            "count(p.id) FILTER (WHERE p.status = 'HIDDEN') AS hidden, "
            "count(p.id) FILTER (WHERE p.status = 'SOLD_OUT') AS sold_out "
            "FROM shop_stores s LEFT JOIN shop_products p ON p.store_id = s.id "
            "GROUP BY s.id ORDER BY s.ready_for_feed DESC, active DESC"
        )
        released = [s for s in stores if s.enabled and s.ready_for_feed]
        _row("магазинов в базе", len(stores))
        _row("выпущено в ленту (enabled + ready_for_feed)", len(released))
        _row(
            "товаров в ленте у выпущенных",
            sum(s.active for s in released),
            "ACTIVE и в наличии; SHOP_DISABLED_CONNECTORS в БД не видно",
        )
        print()
        print(
            f"  {'магазин':<22}{'ключ':<24}{'вып.':>5}{'разм.':>7}{'в ленте':>9}"
            f"{'очер.':>7}{'распр.':>8}  снят"
        )
        for s in stores:
            flag = "да" if s.enabled and s.ready_for_feed else ("выкл" if not s.enabled else "нет")
            synced = f"{s.last_sync_at:%d.%m}" if s.last_sync_at else "—"
            print(
                f"  {s.name[:21]:<22}{s.connector_key[:23]:<24}{flag:>5}{s.placement:>7}"
                f"{s.active:>9}{s.unmapped:>7}{s.sold_out:>8}  {synced}"
            )

        outs = await one(
            "SELECT count(*) AS total, "
            "count(*) FILTER (WHERE created_at >= now() - interval '7 days') AS d7, "
            "count(*) FILTER (WHERE created_at >= now() - interval '30 days') AS d30, "
            "min(created_at) AS first_at FROM shop_out_clicks"
        )
        print()
        _row("уходов в магазин всего", outs.total, "shop_out_clicks, без людей")
        _row("... за 7 дней", outs.d7)
        _row("... за 30 дней", outs.d30)
        _row("первый уход", f"{outs.first_at:%d.%m.%Y}" if outs.first_at else "—")
        print("  уходы по неделям (МСК):")
        for r in await rows(
            "SELECT to_char(date_trunc('week', created_at AT TIME ZONE 'Europe/Moscow'), "
            "'DD.MM') AS w, count(*) AS n FROM shop_out_clicks "
            f"WHERE created_at >= date_trunc('week', now()) - interval '{WEEKS - 1} weeks' "
            "GROUP BY date_trunc('week', created_at AT TIME ZONE 'Europe/Moscow'), 1 "
            "ORDER BY date_trunc('week', created_at AT TIME ZONE 'Europe/Moscow')"
        ):
            _row(f"  с {r.w}", r.n)
        print("  уходы по магазинам (за всё время):")
        for r in await rows(
            "SELECT coalesce(s.name, '— товар удалён') AS name, count(*) AS n "
            "FROM shop_out_clicks c LEFT JOIN shop_products p ON p.id = c.product_id "
            "LEFT JOIN shop_stores s ON s.id = p.store_id GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.name}", r.n)

        people_out = await one(
            "SELECT count(DISTINCT i.user_id) AS ever, "
            "count(DISTINCT i.user_id) FILTER (WHERE i.created_at >= now() - interval '7 days') "
            "AS d7, "
            "count(DISTINCT i.user_id) FILTER (WHERE i.created_at >= now() - interval '30 days') "
            "AS d30 "
            f"FROM shop_out_intents i JOIN users u ON u.id = i.user_id WHERE {counted}"
        )
        print()
        _row("людей, уходивших в магазин (120 дней)", people_out.ever, "shop_out_intents")
        _row("... за 7 дней", people_out.d7)
        _row("... за 30 дней", people_out.d30)
        swiped = await one(
            "SELECT count(DISTINCT x.user_id) FILTER "
            "(WHERE x.created_at >= now() - interval '7 days') AS d7, "
            "count(DISTINCT x.user_id) FILTER "
            "(WHERE x.created_at >= now() - interval '30 days') AS d30, "
            "count(*) FILTER (WHERE x.created_at >= now() - interval '30 days') AS dec30 "
            f"FROM shop_interactions x JOIN users u ON u.id = x.user_id WHERE {counted}"
        )
        _row("людей с решениями по товарам, 7 дней", swiped.d7, "только при FEED_SIGNALS")
        _row("... за 30 дней", swiped.d30)
        _row("решений по товарам за 30 дней", swiped.dec30)
        print("  решения по исходам за 30 дней:")
        for r in await rows(
            "SELECT x.outcome::text AS o, count(*) AS n "
            f"FROM shop_interactions x JOIN users u ON u.id = x.user_id WHERE {counted} "
            "AND x.created_at >= now() - interval '30 days' GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.o}", r.n, _pct(r.n, swiped.dec30))
        # Люди, а не решения: среднее «решений на человека» тянут вверх два-три запойных,
        # а сердечки в `shop_favorites` — состояние (снятое сердце исчезает), не журнал.
        sp = await one(
            "WITH p AS (SELECT x.user_id, count(*) AS n, "
            "count(*) FILTER (WHERE x.outcome = 'HEART') AS hearts, "
            "count(DISTINCT (x.created_at AT TIME ZONE 'Europe/Moscow')::date) AS days, "
            "bool_or(u.created_at >= now() - interval '7 days') AS fresh, "
            "bool_or(u.feed_position = 'free') AS on_free "
            f"FROM shop_interactions x JOIN users u ON u.id = x.user_id WHERE {counted} "
            "AND x.created_at >= now() - interval '7 days' GROUP BY x.user_id) "
            "SELECT count(*) AS people, count(*) FILTER (WHERE fresh) AS fresh, "
            "count(*) FILTER (WHERE hearts > 0) AS hearted, "
            "count(*) FILTER (WHERE days >= 2) AS returned, "
            "count(*) FILTER (WHERE on_free) AS on_free, "
            "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY n), 0) AS med, "
            "coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY n), 0) AS p90, "
            "coalesce(max(n), 0) AS top FROM p"
        )
        print("  люди с решениями за 7 дней, разрез:")
        _row("  зарегистрированы в эти же 7 дней", sp.fresh, _pct(sp.fresh, sp.people))
        _row("  ставили сердечко (журнал HEART)", sp.hearted, _pct(sp.hearted, sp.people))
        _row("  свайпали в 2+ разных дня (МСК)", sp.returned, _pct(sp.returned, sp.people))
        _row("  сейчас стоят на ленте Даром", sp.on_free, _pct(sp.on_free, sp.people))
        _row(
            "  решений на человека: медиана / p90 / макс",
            f"{sp.med:.0f}/{sp.p90:.0f}/{sp.top}",
        )
        fav = await one(
            "SELECT count(*) AS n, count(DISTINCT f.user_id) AS people "
            f"FROM shop_favorites f JOIN users u ON u.id = f.user_id WHERE {live}"
        )
        _row("товаров в сердечках сейчас", fav.n)
        _row("... у людей", fav.people)
        # Топливо для «вещь отвечает на сердечко» (брейншторм 04.10): сколько сохранённого
        # успело измениться с момента сохранения. Мало — значит, одними событиями цены и наличия
        # возвращать людей нечем, нужен ещё и ежедневный повод.
        moved = await one(
            "SELECT count(*) FILTER (WHERE p.price < f.saved_price) AS cheaper, "
            "count(*) FILTER (WHERE p.price > f.saved_price) AS pricier, "
            "count(*) FILTER (WHERE p.status <> 'ACTIVE' OR NOT p.available) AS gone "
            "FROM shop_favorites f JOIN users u ON u.id = f.user_id "
            f"JOIN shop_products p ON p.id = f.product_id WHERE {live}"
        )
        _row("... подешевели с момента сохранения", moved.cheaper, _pct(moved.cheaper, fav.n))
        _row("... подорожали", moved.pricier, _pct(moved.pricier, fav.n))
        _row("... распроданы или сняты", moved.gone, _pct(moved.gone, fav.n))
        # Цепочка до магазина. Кнопка «В магазин» живёт только на экране товара. Открытие товара —
        # объединение `client:product_open` (новый бандл, волна 2 D-183, 12.10: с ЛЮБОГО входа,
        # источник в `props.source`) и `client:shop_card_tap` (старые бандлы: только тап в ленте,
        # магазине и образе) — одно открытие даёт ровно одно из двух. Колонки «экран товара» и
        # «открытий» НЕ вложены и не вычитаются: `screen_view` клиент не повторяет при переходе
        # с товара на товар (App.tsx, тот же экран подряд), а `product_open` пишется на каждое
        # открытие, так что у нового бандла открытий бывает больше, чем экранов. Откуда открывают —
        # разбивка по `source` ниже.
        #
        # D-183 (12.10): уходов в магазин в потоке событий больше нет — колонка «уходов» берётся
        # из журнала `shop_out_clicks` по неделям (там вся сверка с Admitad). Сессия: до D-183 —
        # `session_id` (жизнь access-токена), в строках с человеком — человеко-день по МСК
        # (серверное `shop_feed_loaded` захода не знает).
        session_key = (
            "coalesce(session_id, actor_id || ':' || "
            "((created_at AT TIME ZONE 'Europe/Moscow')::date)::text)"
        )
        print("  цепочка Shop по событиям, по неделям (посев и команду не вычесть, D-60):")
        print(
            f"  {'':<8}{'сессий':>8}{'сердечек':>10}{'сохран.':>9}{'экран':>8}"
            f"{'открытий':>9}{'уходов':>8}"
        )
        print(f"  {'':<8}{'ленты':>8}{'':>10}{'открыт':>9}{'товара':>8}{'товара':>9}{'':>8}")
        chain_types = (
            "'shop_feed_loaded', 'shop_favorite_add', 'client:screen_view', "
            "'client:product_open', 'client:shop_card_tap'"
        )
        week = "date_trunc('week', created_at AT TIME ZONE 'Europe/Moscow')"
        since_weeks = f"date_trunc('week', now()) - interval '{WEEKS - 1} weeks'"
        out_weeks = {
            r.w: int(r.n)
            for r in await rows(
                f"SELECT to_char({week}, 'DD.MM') AS w, count(*) AS n FROM shop_out_clicks "
                f"WHERE created_at >= {since_weeks} GROUP BY {week}, 1"
            )
        }
        for r in await rows(
            f"SELECT to_char({week}, 'DD.MM') AS w, "
            f"count(DISTINCT {session_key}) FILTER (WHERE event_type = 'shop_feed_loaded') "
            "AS feed, "
            "count(*) FILTER (WHERE event_type = 'shop_favorite_add') AS hearts, "
            "count(*) FILTER (WHERE event_type = 'client:screen_view' "
            "AND props->>'screen' = 'Favorites') AS favs, "
            "count(*) FILTER (WHERE event_type = 'client:screen_view' "
            "AND props->>'screen' = 'ShopProduct') AS views, "
            "count(*) FILTER (WHERE event_type IN ('client:product_open', "
            "'client:shop_card_tap')) AS taps "
            "FROM analytics_events "
            f"WHERE event_type IN ({chain_types}) AND created_at >= {since_weeks} "
            f"GROUP BY {week}, 1 ORDER BY {week}"
        ):
            print(
                f"  с {r.w:<6}{r.feed:>8}{r.hearts:>10}{r.favs:>9}{r.views:>8}"
                f"{r.taps:>9}{out_weeks.get(r.w, 0):>8}"
            )
        ses = await one(
            f"WITH s AS (SELECT {session_key} AS k, "
            "bool_or(event_type = 'shop_feed_loaded') AS feed, "
            "bool_or(event_type = 'client:screen_view' AND props->>'screen' = 'ShopProduct') "
            "AS product "
            "FROM analytics_events "
            f"WHERE event_type IN ({chain_types}) AND {session_key} IS NOT NULL "
            "AND created_at >= now() - interval '7 days' GROUP BY 1) "
            "SELECT count(*) FILTER (WHERE feed) AS feed, "
            "count(*) FILTER (WHERE feed AND product) AS product FROM s"
        )
        print("  сессии с лентой Shop за 7 дней:")
        _row("  всего", ses.feed)
        _row("  дошли до экрана товара", ses.product, _pct(ses.product, ses.feed))
        # Уход в магазин по сессии больше не считается — и не должен (D-183): партнёрская метка
        # не связывается ни с сессией, ни с человеком. Люди, уходившие в магазин, — выше
        # (`shop_out_intents`), все уходы — `shop_out_clicks`.
        _row("  ушли в магазин", "—", "по сессии не считается (D-183), см. людей выше")
        print("  откуда открывают товар за 7 дней (только новый бандл, `product_open`):")
        for r in await rows(
            "SELECT coalesce(props->>'source', 'нет поля') AS src, count(*) AS n "
            "FROM analytics_events WHERE event_type = 'client:product_open' "
            "AND created_at >= now() - interval '7 days' GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.src}", r.n)

        # Примерка товара из ленты Shop (05.10, D-0.50; хвосты — T-tryon-shop в TECHDEBT.md).
        # Покрытие отвечает на вопрос T-tryon-shop-2: у какой доли примеряемых товаров кадр
        # выбирает оценка нейронки, а у какой берётся запасной первый кадр.
        cov = await one(
            "SELECT count(*) AS n, count(*) FILTER "
            "(WHERE jsonb_typeof(p.frame_analysis->'frames') = 'object') AS analysed "
            "FROM shop_products p JOIN shop_stores s ON s.id = p.store_id "
            "JOIN categories c ON c.key = p.category_key "
            "WHERE p.status = 'ACTIVE' AND p.available AND s.enabled AND s.ready_for_feed "
            "AND c.group_key IN ('TOPS', 'BOTTOMS', 'DRESSES', 'OUTERWEAR', 'SWIMWEAR')"
        )
        print()
        _row("примеряемых товаров у выпущенных магазинов", cov.n, "взрослые и детские вместе")
        _row("... с оценкой кадров от нейронки", cov.analysed, _pct(cov.analysed, cov.n))
        # Колонка появляется миграцией a7c4e1f9b2d3: скрипт могут запустить раньше деплоя бэка.
        has_col = await one(
            "SELECT count(*) AS n FROM information_schema.columns "
            "WHERE table_name = 'tryon_results' AND column_name = 'shop_product_id'"
        )
        if has_col.n:
            tried = await one(
                "SELECT count(*) AS n, count(DISTINCT r.user_id) AS people "
                f"FROM tryon_results r JOIN users u ON u.id = r.user_id WHERE {counted} "
                "AND r.shop_product_id IS NOT NULL"
            )
            _row("примерок товаров Shop (результатов)", tried.n)
            _row("... у людей", tried.people)
        print("  примерки товаров по способу выбора кадра, 30 дней (события, с посевом):")
        for r in await rows(
            "SELECT coalesce(props->>'frame', '— нет') AS f, count(*) AS n FROM analytics_events "
            "WHERE event_type = 'tryon_succeeded' AND props->>'source' = 'shop' "
            "AND created_at >= now() - interval '30 days' GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.f}", r.n)
        after = await one(
            "SELECT coalesce(sum((props->>'count')::int), 0) AS n FROM analytics_events "
            "WHERE event_type = 'shop_out_context' "
            "AND props->>'after_tryon' = 'true' AND created_at >= now() - interval '30 days'"
        )
        _row("уходов в магазин после примерки, 30 дней", after.n, "с посевом и командой")
        # Откуда нажата кнопка «В магазин» (поле `entry` события `shop_out_context`, 05.10):
        # `tryon` — из шторки примерки, остальное — откуда открыт экран товара. Уходы до бэка
        # 05.10 контекста не имеют вовсе, сборки до поля дают строку «нет».
        print("  уходы в магазин по месту нажатия, 30 дней (события, с посевом и командой):")
        for r in await rows(
            "SELECT coalesce(nullif(props->>'entry', ''), '— нет, старая сборка') AS e, "
            "coalesce(sum((props->>'count')::int), 0) AS n "
            "FROM analytics_events WHERE event_type = 'shop_out_context' "
            "AND created_at >= now() - interval '30 days' GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.e}", r.n)

        # ── ДАРОМ ─────────────────────────────────────────────────────────────────────────
        _head("SWAP ДАРОМ")
        items = await one(
            "SELECT count(*) AS published, "
            "count(*) FILTER (WHERE i.activated_at >= now() - interval '30 days') AS d30, "
            "count(DISTINCT i.owner_id) AS givers "
            f"FROM items i JOIN users u ON u.id = i.owner_id "
            f"WHERE i.activated_at IS NOT NULL AND {counted}"
        )
        _row("вещей опубликовано (прошли модерацию)", items.published)
        _row("... за 30 дней", items.d30)
        _row("людей, публиковавших вещи", items.givers)
        print("  вещи по статусу сейчас:")
        for r in await rows(
            "SELECT i.status AS s, count(*) AS n FROM items i JOIN users u ON u.id = i.owner_id "
            f"WHERE {counted} GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.s}", r.n)
        deals = await one(
            "SELECT count(*) AS created, "
            "count(*) FILTER (WHERE d.created_at >= now() - interval '30 days') AS created30, "
            "count(*) FILTER (WHERE d.status = 'COMPLETED') AS done, "
            "count(*) FILTER (WHERE d.status = 'COMPLETED' "
            "AND d.settled_at >= now() - interval '30 days') AS done30, "
            "count(*) FILTER (WHERE d.status = 'CANCELLED') AS cancelled, "
            "count(DISTINCT d.receiver_id) FILTER (WHERE d.status = 'COMPLETED') AS receivers "
            "FROM deals d JOIN users g ON g.id = d.giver_id JOIN users u ON u.id = d.receiver_id "
            f"WHERE {counted} AND {counted_giver}"
        )
        _row("заявок «Хочу забрать» (сделок) всего", deals.created)
        _row("... за 30 дней", deals.created30)
        _row("передач завершено (COMPLETED)", deals.done)
        _row("... за 30 дней", deals.done30)
        _row("сделок отменено", deals.cancelled)
        _row("людей, забравших вещь", deals.receivers)
        # Та же формула, что `liquidity_cohort_sql` (CRM «Ликвидность»), но когорты по месяцам и
        # без вещей моложе 72 часов: у них часы ещё идут, и они занижали бы свежий месяц.
        print("  ликвидность 72 ч по месяцу публикации (как в CRM, без вещей моложе 72 ч):")
        for r in await rows(
            "SELECT to_char(date_trunc('month', i.activated_at AT TIME ZONE 'Europe/Moscow'), "
            "'YYYY-MM') AS m, count(*) AS n, "
            "count(*) FILTER (WHERE i.status = 'HANDED_OVER' "
            "AND i.terminal_at <= i.activated_at + interval '72 hours') AS ok "
            "FROM items i JOIN users u ON u.id = i.owner_id "
            f"WHERE i.activated_at IS NOT NULL AND {counted} "
            "AND i.activated_at <= now() - interval '72 hours' GROUP BY 1 ORDER BY 1"
        ):
            _row(f"  {r.m}", f"{r.ok}/{r.n}", _pct(r.ok, r.n))
        liq = await one(
            "SELECT count(*) AS n, count(*) FILTER (WHERE i.status = 'HANDED_OVER' "
            "AND i.terminal_at <= i.activated_at + interval '72 hours') AS ok "
            "FROM items i JOIN users u ON u.id = i.owner_id "
            f"WHERE {counted} AND i.activated_at >= now() - interval '33 days' "
            "AND i.activated_at <= now() - interval '72 hours'"
        )
        _row("ликвидность 72 ч, когорта 30 дней", f"{liq.ok}/{liq.n}", _pct(liq.ok, liq.n))
        print("  города вещей в ленте сейчас (ACTIVE):")
        for r in await rows(
            "SELECT coalesce(u.city, '— не указан') AS c, count(*) AS n "
            "FROM items i JOIN users u ON u.id = i.owner_id "
            f"WHERE i.status = 'ACTIVE' AND {counted} GROUP BY 1 ORDER BY 2 DESC LIMIT 8"
        ):
            _row(f"  {r.c}", r.n)

        # ── ГАРДЕРОБ, ПРИМЕРКА, ДЕНЬГИ, ПРОМО ─────────────────────────────────────────────
        _head("ГАРДЕРОБ, ПРИМЕРКА, ДЕНЬГИ, ПРОМО")
        wr = await one(
            "SELECT count(*) FILTER (WHERE n >= 1) AS any1, "
            "count(*) FILTER (WHERE n >= 3) AS any3, count(*) FILTER (WHERE n >= 10) AS any10, "
            "percentile_disc(0.5) WITHIN GROUP (ORDER BY n) AS med FROM ("
            "SELECT w.user_id, count(*) AS n FROM wardrobe_items w "
            f"JOIN users u ON u.id = w.user_id WHERE {live} GROUP BY w.user_id) t"
        )
        _row("людей со шкафом (≥1 вещь)", wr.any1, _pct(wr.any1, tot.alive))
        _row("... ≥3 вещей", wr.any3)
        _row("... ≥10 вещей", wr.any10)
        _row("медиана вещей в заведённом шкафу", wr.med if wr.med is not None else "—")
        print("  вещи шкафа по источнику:")
        for r in await rows(
            "SELECT w.source_type AS s, count(*) AS n FROM wardrobe_items w "
            f"JOIN users u ON u.id = w.user_id WHERE {live} GROUP BY 1 ORDER BY 2 DESC"
        ):
            _row(f"  {r.s}", r.n)
        tr = await one(
            "SELECT "
            "count(*) FILTER (WHERE event_type = 'tryon_succeeded') AS item_all, "
            "count(*) FILTER (WHERE event_type = 'tryon_succeeded' "
            "AND created_at >= now() - interval '30 days') AS item30, "
            "count(*) FILTER (WHERE event_type = 'look_tryon_succeeded') AS look_all, "
            "count(*) FILTER (WHERE event_type = 'look_tryon_succeeded' "
            "AND created_at >= now() - interval '30 days') AS look30 "
            "FROM analytics_events "
            "WHERE event_type IN ('tryon_succeeded', 'look_tryon_succeeded')"
        )
        _row("примерок вещи удалось (всё время)", tr.item_all, "analytics_events, с посевом")
        _row("... за 30 дней", tr.item30)
        _row("примерок образа удалось (всё время)", tr.look_all)
        _row("... за 30 дней", tr.look30)
        paid = "p.status IN ('SUCCEEDED', 'REFUNDED')"
        pay = await one(
            f"SELECT count(*) FILTER (WHERE {paid}) AS paid, "
            f"coalesce(sum(p.amount_rub) FILTER (WHERE {paid}), 0) AS rub, "
            "coalesce(sum(p.refunded_kop), 0) / 100 AS refunded_rub, "
            f"count(DISTINCT p.user_id) FILTER (WHERE {paid}) AS payers, "
            "count(*) FILTER (WHERE p.status = 'PENDING') AS pending "
            f"FROM payments p JOIN users u ON u.id = p.user_id WHERE {counted}"
        )
        _row("оплат прошло", pay.paid)
        _row("... на сумму, ₽", pay.rub)
        _row("... возвращено, ₽", pay.refunded_rub)
        _row("платящих людей", pay.payers)
        _row("платежей висит в PENDING", pay.pending)
        promo = await one(
            "SELECT count(*) AS n, coalesce(sum(t.amount), 0) AS pts, "
            "count(DISTINCT t.user_id) AS people "
            f"FROM points_transactions t JOIN users u ON u.id = t.user_id "
            f"WHERE t.type = 'PROMO' AND {counted}"
        )
        _row("погашений промокодов", promo.n, f"{promo.people} чел., {promo.pts} баллов")

        await conn.rollback()
    await engine.dispose()
    print()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
