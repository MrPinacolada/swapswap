#!/usr/bin/env python3
"""Базовый замер гардероба — шаг 4 порядка сборки (docs/architecture/wardrobe-core.md §8).

ЗАЧЕМ ИМЕННО СЕЙЧАС. Шаг 5 (журнал носки) гейты договорились не начинать, пока не станет известна
наполненность шкафов: «порог не постулировать, а вычитать SQL» (блокирующая правка №9). Спор
PM против BA/ux/impeccable о том, ядро это или бэклог, упирается в число, которого ни у кого нет.

И вторая причина, срочная: шаги 2-3 (D-106, D-107) ЕЩЁ НЕ ВЫКАЧЕНЫ. Прогнав замер до выката,
получаем линию «до», с которой их и сравнивать. После выката такой возможности уже не будет.

ВРЕМЕННЫЙ ФАЙЛ. Живёт в образе бэкенда только чтобы владелец мог снять числа с прода: прод-БД
наружу не смотрит (Coolify), локально её не прочитать. Снять после того, как замер прогнан —
вместе со строкой `COPY scripts ./scripts` в `backend/Dockerfile`.

В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend), без аргументов:

    python scripts/wardrobe_baseline.py

Адрес базы берётся из окружения контейнера; если переменной нет — из настроек приложения.
Окно событий — 14 дней, меняется `DAYS=30`.

Локально:

    DATABASE_URL=postgresql+asyncpg://... python3 backend/scripts/wardrobe_baseline.py

ЧЕГО ЭТОТ СКРИПТ НЕ УМЕЕТ, И ПОЧЕМУ (читать до того, как цитировать числа):

1. «Доля ЮЗЕРОВ, открывших гардероб, от MAU» не считается в принципе. `user_id` запрещён в props
   событий политикой ПД (D-60, `_FORBIDDEN_PROP_KEYS`), а колонки user_id у `analytics_events`
   нет — она обязана переживать удаление аккаунта. Единственная зацепка — `session_id`, поэтому
   считаем долю СЕССИЙ. Это близкая, но другая величина: активный человек даёт много сессий.
2. Посевные аккаунты (`users.is_seed`) вычитаются ТОЛЬКО из счётчиков по таблицам. В событиях их
   не отфильтровать — связи с юзером нет. Если посевом наполняли шкафы с живого устройства, доля
   сессий завышена.
3. Сравнение свайпов «тронул гардероб против нет» — корреляция, а не эффект. Человек, дошедший до
   гардероба, уже вовлечён; приписывать разницу гардеробу нельзя.
"""

from __future__ import annotations

import asyncio
import os
import sys

# Один запрос на блок. Читаемость здесь важнее экономии round-trip'ов: это скрипт, который
# запускают руками раз в две недели, а не горячий путь.

FILL_SQL = """
WITH own AS (
    SELECT wi.user_id,
           count(*)                                                        AS total,
           count(*) FILTER (WHERE wi.source_type = 'OWN')                  AS own_items,
           count(*) FILTER (WHERE wi.source_type = 'FEED_ITEM')            AS feed_items,
           count(*) FILTER (WHERE wi.custom_category_id IS NOT NULL)       AS on_shelves
    FROM wardrobe_items wi
    JOIN users u ON u.id = wi.user_id AND NOT u.is_seed
    GROUP BY wi.user_id
)
SELECT count(*)                                                   AS users_with_wardrobe,
       coalesce(sum(total), 0)                                    AS items_total,
       coalesce(sum(own_items), 0)                                AS own_total,
       coalesce(sum(feed_items), 0)                               AS feed_total,
       coalesce(sum(on_shelves), 0)                               AS shelved_total,
       coalesce(round(avg(total)::numeric, 1), 0)                 AS avg_items,
       coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY total), 0)  AS p50,
       coalesce(percentile_cont(0.75) WITHIN GROUP (ORDER BY total), 0) AS p75,
       coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY total), 0)  AS p90,
       coalesce(max(total), 0)                                    AS max_items,
       count(*) FILTER (WHERE total >= 3)                         AS users_3plus,
       count(*) FILTER (WHERE total >= 10)                        AS users_10plus,
       count(*) FILTER (WHERE own_items >= 40)                    AS users_near_own_cap
FROM own
"""

# Порог «≥3 вещи» — не выдумка скрипта: это порог, на котором приложение считает шкаф пригодным
# для сборки образа (копирайт пустого экрана, блокирующая правка №9 запрещает его менять).
# «≥40 своих» — близость к капу 50 (D-66): если таких заметно, подъём лимита перестаёт быть
# теоретическим.

TOTALS_SQL = """
SELECT (SELECT count(*) FROM users WHERE NOT is_seed)                                AS users_total,
       (SELECT count(*) FROM looks l JOIN users u ON u.id = l.user_id
         AND NOT u.is_seed)                                                          AS looks_total,
       (SELECT count(DISTINCT l.user_id) FROM looks l JOIN users u ON u.id = l.user_id
         AND NOT u.is_seed)                                                          AS look_users
"""

BUCKETS_SQL = """
SELECT CASE WHEN wi.custom_category_id IS NOT NULL THEN 'полка'
            ELSE coalesce(wi.group_key, '(без группы)') END AS bucket,
       count(*) AS n
FROM wardrobe_items wi
JOIN users u ON u.id = wi.user_id AND NOT u.is_seed
GROUP BY 1
ORDER BY n DESC
"""

# Сессии: событий гардероба и конца сессии. `session_id` считает сервер (не клиент), поэтому
# джойн по нему честный. NULL-сессии отбрасываем — по ним ничего не сказать.
SESSIONS_SQL = """
WITH wardrobe_sessions AS (
    SELECT DISTINCT session_id
    FROM analytics_events
    WHERE event_type = 'client:screen_view'
      AND props->>'screen' IN ('Wardrobe', 'Looks', 'LookComposer')
      AND session_id IS NOT NULL
      AND created_at >= now() - make_interval(days => %(days)s)
),
ends AS (
    SELECT session_id,
           coalesce((props->>'swipes_take')::int, 0) + coalesce((props->>'swipes_skip')::int, 0)
               AS swipes
    FROM analytics_events
    WHERE event_type = 'client:session_end'
      AND session_id IS NOT NULL
      AND created_at >= now() - make_interval(days => %(days)s)
)
SELECT count(*)                                                        AS sessions,
       count(*) FILTER (WHERE w.session_id IS NOT NULL)                AS wardrobe_sessions,
       coalesce(round(avg(e.swipes) FILTER (WHERE w.session_id IS NOT NULL)::numeric, 1), 0)
                                                                       AS swipes_touched,
       coalesce(round(avg(e.swipes) FILTER (WHERE w.session_id IS NULL)::numeric, 1), 0)
                                                                       AS swipes_other
FROM ends e
LEFT JOIN wardrobe_sessions w ON w.session_id = e.session_id
"""

# Воронка примерки ОБРАЗА — линия «до» для D-107.
#
# ⚠️ Первая редакция путала две разные фичи и врала (поймано на первом же прогоне 2026-08-19:
# «примерок» вышло больше, чем нажатий на кнопку). `tryon_started`/`tryon_spend` — это примерка
# ОДНОЙ ВЕЩИ из ленты (`/tryon`, D-55), совершенно другой продукт. Примерка образа пишет
# `look_tryon_started` (api/wardrobe.py). Теперь считаем их отдельно и не складываем.
TRYON_SQL = """
SELECT CASE
         WHEN event_type = 'client:screen_view'            THEN 'образ 1. открыл конструктор'
         WHEN props->>'target' = 'look_build_from_item'    THEN 'образ 0. вход из вещи (D-107)'
         WHEN props->>'target' = 'look_tryon_open'         THEN 'образ 2. нажал «Примерить»'
         WHEN event_type = 'look_tryon_started'            THEN 'образ 3. примерка пошла'
         WHEN event_type = 'look_tryon_no_credits'         THEN 'образ !  упёрся в лимит'
         WHEN event_type = 'tryon_started'                 THEN 'вещь  — примерка (другая фича)'
         WHEN event_type = 'tryon_spend'                   THEN 'вещь  — списание (другая фича)'
         ELSE                                                   'вещь  ! лимит (другая фича)'
       END AS step,
       count(*) AS n
FROM analytics_events
WHERE created_at >= now() - make_interval(days => %(days)s)
  AND (event_type IN ('look_tryon_started', 'look_tryon_no_credits',
                      'tryon_started', 'tryon_spend', 'tryon_no_credits')
       OR (event_type = 'client:tap'
           AND props->>'target' IN ('look_tryon_open', 'look_build_from_item'))
       OR (event_type = 'client:screen_view' AND props->>'screen' = 'LookComposer'))
GROUP BY 1
ORDER BY 1
"""


def _resolve_url() -> str | None:
    """Адрес базы: переменная окружения, иначе настройки приложения.

    Второй путь — ради запуска в контейнере: там DATABASE_URL уже лежит в окружении, но если
    Coolify отдаёт его под другим именем, настройки всё равно знают правду. Синхронную форму
    (`postgresql://`) приводим к asyncpg — движок здесь асинхронный, и падать на этом ради
    буквоедства незачем.
    """
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            from app.core.config import get_settings

            url = get_settings().database_url
        except Exception:  # noqa: BLE001 — вне контейнера пакета app просто нет, это не ошибка
            return None
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def main() -> int:
    url = _resolve_url()
    if not url:
        print("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения", file=sys.stderr)
        return 2
    days = int(os.environ.get("DAYS", "14"))

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        fill = (await conn.execute(text(FILL_SQL))).one()
        totals = (await conn.execute(text(TOTALS_SQL))).one()
        buckets = (await conn.execute(text(BUCKETS_SQL))).all()
        # `make_interval(days => :days)` — параметр, а не конкатенация: интервал из строки это
        # инъекция, даже когда строку сочиняем мы сами.
        sessions = (
            await conn.execute(text(SESSIONS_SQL.replace("%(days)s", ":days")), {"days": days})
        ).one()
        tryon = (
            await conn.execute(text(TRYON_SQL.replace("%(days)s", ":days")), {"days": days})
        ).all()
    await engine.dispose()

    print("═══ ШКАФЫ (все время, без посевных) ═══")
    if fill.users_with_wardrobe == 0:
        print("  ни одного шкафа — считать нечего")
    else:
        share = fill.users_with_wardrobe / totals.users_total * 100 if totals.users_total else 0
        print(
            f"  завели шкаф:      {fill.users_with_wardrobe} из {totals.users_total} ({share:.1f}%)"
        )
        print(
            f"  вещей всего:      {fill.items_total}  "
            f"(свои {fill.own_total} · импорт {fill.feed_total})"
        )
        print(f"  на полках:        {fill.shelved_total}")
        print(
            f"  вещей на юзера:   медиана {fill.p50:.0f} · p75 {fill.p75:.0f} · "
            f"p90 {fill.p90:.0f} · макс {fill.max_items} · среднее {fill.avg_items}"
        )
        print(f"  шкафов ≥3 вещей:  {fill.users_3plus}   (порог сборки образа)")
        print(f"  шкафов ≥10 вещей: {fill.users_10plus}")
        print(f"  ≥40 своих фото:   {fill.users_near_own_cap}   (близко к капу 50, D-66)")
        print(f"  образов собрано:  {totals.looks_total} у {totals.look_users} чел.")

    if buckets:
        print("\n  где лежат вещи:")
        for b in buckets:
            print(f"    {b.n:>5}  {b.bucket}")

    print(f"\n═══ СЕССИИ (за {days} дн.) ═══")
    if sessions.sessions == 0:
        print("  сессий с `client:session_end` нет — событие самое ненадёжное (эмитится в фоне)")
    else:
        share = sessions.wardrobe_sessions / sessions.sessions * 100
        print(f"  сессий всего:     {sessions.sessions}")
        print(f"  с гардеробом:     {sessions.wardrobe_sessions} ({share:.1f}%)")
        print(
            f"  свайпов/сессию:   тронувшие гардероб {sessions.swipes_touched} · "
            f"остальные {sessions.swipes_other}"
        )
        print(
            "  ⚠️ это КОРРЕЛЯЦИЯ: дошедший до гардероба уже вовлечён — "
            "эффект гардеробу не приписывать"
        )

    print(f"\n═══ ПРИМЕРКА (за {days} дн.) — «образ» и «вещь» это РАЗНЫЕ фичи ═══")
    if not tryon:
        print("  событий нет")
    else:
        for t in tryon:
            print(f"    {t.n:>5}  {t.step}")
        print(
            "  `look_build_from_item` появится только после выката D-107 — "
            "сейчас его быть не должно"
        )

    print(
        "\n⚠️ Доля СЕССИЙ, а не людей: user_id в событиях запрещён (D-60), связать сессии с "
        "аккаунтом нечем.\n⚠️ Посевные вычтены только из счётчиков по таблицам; "
        "в событиях их не видно."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
