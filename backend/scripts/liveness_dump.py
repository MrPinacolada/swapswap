#!/usr/bin/env python3
# ruff: noqa: S608, E501 — SQL собирается из констант модуля (ввода извне нет); строки SQL длинные.
"""Насколько живое приложение (запрос владельца 2026-10-12): активные люди по дням, что делают
чаще и реже, как часто свайпают, возвращаются ли. Выход — JSON для страницы-отчёта.

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend):

    python scripts/liveness_dump.py > /tmp/liveness.json && cat /tmp/liveness.json
    SEED=1 python scripts/liveness_dump.py     # включить посевные аккаунты
    DAYS=90 python scripts/liveness_dump.py    # окно рядов (по умолчанию 60 дней)

Если скрипт ещё не доехал деплоем — положить файлом и запустить так:

    PYTHONPATH=/app python /tmp/liveness_dump.py > /tmp/liveness.json

Только чтение: транзакция `READ ONLY`, запись база отобьёт сама. Сводка словами уходит в stderr,
JSON — в stdout.

КОГО СЧИТАЕМ — как `traction_dump.py`: без учёток CRM (`admin:%`), своих номеров команды и
посевных (`is_seed`), если не задан SEED=1. Удалённые аккаунты: их прошлые действия в активности
остаются, в «живых людях» их нет.

ЧТО ТАКОЕ «АКТИВНЫЙ» ЗДЕСЬ. В отличие от DAU в CRM (`admin_analytics._activity`), здесь есть лента
Shop: решения по карточкам (`shop_interactions`: сердечко, пропуск, снятие сердечка, в шкаф,
поиск) и уходы в магазин (`shop_out_intents`). Плюс Даром (лайк, смахивание, загрузка вещи,
заявка, принятие, чат), гардероб, образы, примерки. Чистый просмотр без единого действия сюда не
попадает: у клиентских событий нет user_id (D-60), их считаем отдельно — по анонимным запускам.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: Свои аккаунты команды — те же, что в funnel_dump.py и traction_dump.py.
EXCLUDE_PHONES = ("+79179187957", "+79656086813")
TZ = "Europe/Moscow"

#: Действия: (ключ, подпись, SQL с колонками uid, at). Порядок — как в отчёте.
ACTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "shop_heart",
        "Shop: сердечко",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'HEART'",
    ),
    (
        "shop_skip",
        "Shop: пропуск",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'SKIP'",
    ),
    (
        "shop_unheart",
        "Shop: снять сердечко",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'UNHEART'",
    ),
    (
        "shop_wardrobe",
        "Shop: в шкаф",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'WARDROBE'",
    ),
    (
        "shop_search",
        "Shop: поиск",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'SEARCH'",
    ),
    ("shop_out", "Shop: уход в магазин", "SELECT user_id, created_at FROM shop_out_intents"),
    ("darom_like", "Даром: сердечко", "SELECT user_id, created_at FROM favorites"),
    ("darom_skip", "Даром: смахнуть", "SELECT user_id, created_at FROM swipe_lefts"),
    ("item_upload", "Даром: выложить вещь", "SELECT owner_id, created_at FROM items"),
    ("deal_request", "Даром: «Хочу забрать»", "SELECT receiver_id, created_at FROM deals"),
    (
        "deal_accept",
        "Даром: принять заявку",
        "SELECT giver_id, accepted_at FROM deals WHERE accepted_at IS NOT NULL",
    ),
    (
        "chat",
        "Чат сделки",
        "SELECT sender_id, created_at FROM chat_messages WHERE sender_id IS NOT NULL",
    ),
    ("wardrobe_add", "Гардероб: добавить вещь", "SELECT user_id, created_at FROM wardrobe_items"),
    ("look_create", "Собрать образ", "SELECT user_id, created_at FROM looks"),
    (
        "tryon",
        "Примерка",
        "SELECT user_id, created_at FROM tryon_credits WHERE type::text = 'SPEND'",
    ),
)
SWIPE_KEYS = ("shop_heart", "shop_skip", "darom_like", "darom_skip")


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


def _say(msg: str) -> None:
    print(msg, file=sys.stderr)


async def main() -> int:  # noqa: C901, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        _say("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения")
        return 2

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    with_seed = os.environ.get("SEED") == "1"
    days = max(14, min(int(os.environ.get("DAYS", "60")), 180))
    phones = ", ".join(f"'{p}'" for p in EXCLUDE_PHONES)
    counted = f"u.phone NOT LIKE 'admin:%' AND u.phone NOT IN ({phones})" + (
        "" if with_seed else " AND u.is_seed = false"
    )
    live = f"{counted} AND u.deleted_at IS NULL"
    people = f"SELECT u.id FROM users u WHERE {counted}"
    union = " UNION ALL ".join(
        f"SELECT '{key}' AS kind, t.uid, t.at FROM ({sql}) AS t(uid, at)"
        for key, _l, sql in ACTIONS
    )
    # Все действия людей «в счёте» за окно, с днём по Москве.
    acts = (
        f"WITH people AS ({people}), raw AS ({union}) "
        f"SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day FROM raw r "
        f"JOIN people p ON p.id = r.uid WHERE r.at >= now() - interval '{days} days'"
    )
    now = datetime.now(UTC)
    out: dict[str, object] = {
        "generated_at": now.isoformat(),
        "window_days": days,
        "with_seed": with_seed,
        "tz": TZ,
        "actions": [{"key": k, "label": label} for k, label, _s in ACTIONS],
    }

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.execute(text("SET TRANSACTION READ ONLY"))

        async def rows(sql: str) -> list[object]:
            return list((await conn.execute(text(sql))).all())

        async def one(sql: str) -> object:
            return (await conn.execute(text(sql))).one()

        # ── люди ─────────────────────────────────────────────────────────────────────────
        p = await one(
            "SELECT count(*) AS total, "
            f"count(*) FILTER (WHERE u.created_at >= now() - interval '7 days') AS new_7d, "
            f"count(*) FILTER (WHERE u.created_at >= now() - interval '30 days') AS new_30d, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date) AS seen_today, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 6) AS seen_7d, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 29) AS seen_30d, "
            "count(*) FILTER (WHERE u.last_app_seen_on IS NULL) AS seen_never "
            f"FROM users u WHERE {live}"
        )
        out["people"] = dict(p._mapping)  # type: ignore[attr-defined]
        out["signups_by_day"] = [
            {"day": str(r.day), "count": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT (u.created_at AT TIME ZONE '{TZ}')::date AS day, count(*) AS n FROM users u "
                f"WHERE {counted} AND u.created_at >= now() - interval '{days} days' GROUP BY 1 ORDER BY 1"
            )
        ]
        out["platforms"] = [
            {"platform": r.platform, "users": int(r.n), "seen_7d": int(r.s7)}  # type: ignore[attr-defined]
            for r in await rows(
                "SELECT u.last_platform AS platform, count(*) AS n, "
                f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 6) AS s7 "
                f"FROM users u WHERE {live} GROUP BY 1 ORDER BY 2 DESC"
            )
        ]

        # ── активные по дням: DAU, WAU и MAU скользящие ──────────────────────────────────
        daily = await rows(
            f"WITH a AS ({acts}), days AS (SELECT generate_series("
            f"(now() AT TIME ZONE '{TZ}')::date - {days - 1}, (now() AT TIME ZONE '{TZ}')::date, "
            "interval '1 day')::date AS d) "
            "SELECT d.d AS day, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day = d.d) AS dau, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day BETWEEN d.d - 6 AND d.d) AS wau, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day BETWEEN d.d - 29 AND d.d) AS mau, "
            "(SELECT count(*) FROM a WHERE a.day = d.d) AS actions "
            "FROM days d ORDER BY d.d"
        )
        out["active_by_day"] = [
            {
                "day": str(r.day),
                "dau": int(r.dau),
                "wau": int(r.wau),
                "mau": int(r.mau),
                "actions": int(r.actions),
            }  # type: ignore[attr-defined]
            for r in daily
        ]

        # ── что делают: за 30 и 7 дней ──────────────────────────────────────────────────
        def breakdown_sql(window: int) -> str:
            return (
                f"WITH a AS ({acts}) SELECT kind, count(*) AS events, count(DISTINCT uid) AS users, "
                f"count(DISTINCT (uid, day)) AS user_days FROM a "
                f"WHERE a.at >= now() - interval '{window} days' GROUP BY kind"
            )

        for window in (7, 30):
            got = {r.kind: r for r in await rows(breakdown_sql(window))}  # type: ignore[attr-defined]
            total = await one(
                f"WITH a AS ({acts}) SELECT count(DISTINCT uid) AS users FROM a "
                f"WHERE a.at >= now() - interval '{window} days'"
            )
            out[f"actions_{window}d"] = {
                "active_users": int(total.users),  # type: ignore[attr-defined]
                "by_kind": [
                    {
                        "key": key,
                        "events": int(got[key].events) if key in got else 0,
                        "users": int(got[key].users) if key in got else 0,
                        "user_days": int(got[key].user_days) if key in got else 0,
                    }
                    for key, _l, _s in ACTIONS
                ],
            }

        # ── свайпы ──────────────────────────────────────────────────────────────────────
        kinds = ", ".join(f"'{k}'" for k in SWIPE_KEYS)
        out["swipes_by_day"] = [
            {
                "day": str(r.day),
                "shop": int(r.shop),
                "darom": int(r.darom),
                "swipers": int(r.swipers),
            }  # type: ignore[attr-defined]
            for r in await rows(
                f"WITH a AS ({acts}) SELECT day, "
                "count(*) FILTER (WHERE kind IN ('shop_heart','shop_skip')) AS shop, "
                "count(*) FILTER (WHERE kind IN ('darom_like','darom_skip')) AS darom, "
                f"count(DISTINCT uid) FILTER (WHERE kind IN ({kinds})) AS swipers "
                "FROM a GROUP BY day ORDER BY day"
            )
        ]
        per = await one(
            f"WITH a AS ({acts}), d AS (SELECT uid, day, count(*) AS n FROM a "
            f"WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' GROUP BY uid, day) "
            "SELECT count(*) AS swiper_days, "
            "coalesce(avg(n), 0) AS avg, "
            "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY n), 0) AS p50, "
            "coalesce(percentile_cont(0.75) WITHIN GROUP (ORDER BY n), 0) AS p75, "
            "coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY n), 0) AS p90, "
            "coalesce(max(n), 0) AS max, "
            "count(*) FILTER (WHERE n < 10) AS b_1_9, "
            "count(*) FILTER (WHERE n BETWEEN 10 AND 49) AS b_10_49, "
            "count(*) FILTER (WHERE n BETWEEN 50 AND 99) AS b_50_99, "
            "count(*) FILTER (WHERE n >= 100) AS b_100 FROM d"
        )
        out["swipes_per_user_day_30d"] = {
            k: (float(v) if isinstance(v, (int, float)) or v is not None else None)
            for k, v in dict(per._mapping).items()  # type: ignore[attr-defined]
        }
        freq = await one(
            f"WITH a AS ({acts}), d AS (SELECT uid, count(DISTINCT day) AS days FROM a "
            f"WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' GROUP BY uid) "
            "SELECT count(*) AS swipers, "
            "count(*) FILTER (WHERE days = 1) AS d1, "
            "count(*) FILTER (WHERE days BETWEEN 2 AND 3) AS d2_3, "
            "count(*) FILTER (WHERE days BETWEEN 4 AND 9) AS d4_9, "
            "count(*) FILTER (WHERE days >= 10) AS d10 FROM d"
        )
        out["swipe_days_per_user_30d"] = {k: int(v) for k, v in dict(freq._mapping).items()}  # type: ignore[attr-defined]
        out["swipe_hours_msk_30d"] = [
            {"hour": int(r.h), "count": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"WITH a AS ({acts}) SELECT extract(hour FROM a.at AT TIME ZONE '{TZ}')::int AS h, "
                f"count(*) AS n FROM a WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' "
                "GROUP BY 1 ORDER BY 1"
            )
        ]

        # ── возвращаются ли: недельные когорты по регистрации ───────────────────────────
        cohorts = await rows(
            f"WITH people AS (SELECT u.id, date_trunc('week', u.created_at AT TIME ZONE '{TZ}')::date AS wk "
            f"FROM users u WHERE {counted} AND u.created_at >= now() - interval '10 weeks'), "
            f"raw AS ({union}), "
            f"a AS (SELECT r.uid, date_trunc('week', r.at AT TIME ZONE '{TZ}')::date AS wk FROM raw r "
            "JOIN people p ON p.id = r.uid GROUP BY 1, 2) "
            "SELECT p.wk AS cohort, count(DISTINCT p.id) AS size, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk) AS w0, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 7) AS w1, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 14) AS w2, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 21) AS w3, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 28) AS w4 "
            "FROM people p LEFT JOIN a ON a.uid = p.id GROUP BY 1 ORDER BY 1"
        )
        out["cohorts_weekly"] = [
            {k: (str(v) if k == "cohort" else int(v)) for k, v in dict(r._mapping).items()}  # type: ignore[attr-defined]
            for r in cohorts
        ]

        # ── давность последнего действия у живых людей ──────────────────────────────────
        rec = await one(
            f"WITH raw AS ({union}), last AS (SELECT uid, max(at) AS at FROM raw GROUP BY uid) "
            "SELECT count(*) FILTER (WHERE l.at >= now() - interval '1 day') AS d1, "
            "count(*) FILTER (WHERE l.at < now() - interval '1 day' AND l.at >= now() - interval '7 days') AS d2_7, "
            "count(*) FILTER (WHERE l.at < now() - interval '7 days' AND l.at >= now() - interval '30 days') AS d8_30, "
            "count(*) FILTER (WHERE l.at < now() - interval '30 days') AS d31, "
            "count(*) FILTER (WHERE l.at IS NULL) AS never "
            f"FROM users u LEFT JOIN last l ON l.uid = u.id WHERE {live}"
        )
        out["last_action_recency"] = {k: int(v) for k, v in dict(rec._mapping).items()}  # type: ignore[attr-defined]

        # ── анонимные события клиента: запуски и экраны ─────────────────────────────────
        out["app_opens_by_day"] = [
            {"day": str(r.day), "launches": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT (created_at AT TIME ZONE '{TZ}')::date AS day, count(DISTINCT session_id) AS n "
                "FROM analytics_events WHERE lower(event_type) = 'client:app_open' "
                f"AND created_at >= now() - interval '{days} days' GROUP BY 1 ORDER BY 1"
            )
        ]
        # Псевдоним не `t`: у строки результата SQLAlchemy это служебное свойство.
        out["client_events_30d"] = [
            {"event": r.etype, "events": int(r.n), "sessions": int(r.s)}  # type: ignore[attr-defined]
            for r in await rows(
                "SELECT lower(event_type) AS etype, count(*) AS n, count(DISTINCT session_id) AS s "
                "FROM analytics_events WHERE created_at >= now() - interval '30 days' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 60"
            )
        ]
        # Экраны и нажатия — по свойствам клиентских событий (`screen`, `target`), 30 дней.
        out["screens_30d"] = [
            {"screen": r.name, "views": int(r.n), "sessions": int(r.s)}  # type: ignore[attr-defined]
            for r in await rows(
                "SELECT props->>'screen' AS name, count(*) AS n, count(DISTINCT session_id) AS s "
                "FROM analytics_events WHERE lower(event_type) = 'client:screen_view' "
                "AND created_at >= now() - interval '30 days' AND props ? 'screen' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 40"
            )
        ]
        out["taps_30d"] = [
            {"target": r.name, "taps": int(r.n), "sessions": int(r.s)}  # type: ignore[attr-defined]
            for r in await rows(
                "SELECT props->>'target' AS name, count(*) AS n, count(DISTINCT session_id) AS s "
                "FROM analytics_events WHERE lower(event_type) = 'client:tap' "
                "AND created_at >= now() - interval '30 days' AND props ? 'target' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 40"
            )
        ]
        # Длина сессии из `client:session_end.duration_sec` (клиент шлёт при уходе в фон).
        sess = await one(
            "WITH d AS (SELECT (props->>'duration_sec')::numeric AS sec FROM analytics_events "
            "WHERE lower(event_type) = 'client:session_end' AND created_at >= now() - interval '30 days' "
            "AND props->>'duration_sec' ~ '^[0-9]+(\\.[0-9]+)?$') "
            "SELECT count(*) AS sessions, "
            "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY sec), 0) AS p50, "
            "coalesce(percentile_cont(0.75) WITHIN GROUP (ORDER BY sec), 0) AS p75, "
            "coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY sec), 0) AS p90, "
            "count(*) FILTER (WHERE sec < 30) AS s_lt30, "
            "count(*) FILTER (WHERE sec >= 30 AND sec < 120) AS s_30_120, "
            "count(*) FILTER (WHERE sec >= 120 AND sec < 600) AS s_2_10m, "
            "count(*) FILTER (WHERE sec >= 600) AS s_10m FROM d"
        )
        out["sessions_30d"] = {k: float(v) for k, v in dict(sess._mapping).items()}  # type: ignore[attr-defined]

    await engine.dispose()

    a30 = out["actions_30d"]
    last = out["active_by_day"][-1] if out["active_by_day"] else {}  # type: ignore[index]
    _say(
        f"живых людей {out['people']['total']}, активных за 30 дней {a30['active_users']}, "  # type: ignore[index]
        f"сегодня {last.get('dau')}, за 7 дней {last.get('wau')}"
    )
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
