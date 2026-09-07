#!/usr/bin/env python3
"""Сверка сетки «Деньги → Фичи» с базой: сырые счётчики по календарным месяцам МСК.

ТОЛЬКО ЧТЕНИЕ. Скрипт не пишет в базу ничего — ни строк, ни настроек; его можно гонять на проде
в любой момент.

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → ресурс backend → Terminal):

    python scripts/money_crosscheck.py            # последние 6 месяцев
    MONTHS=3 python scripts/money_crosscheck.py   # другое окно
    SEED=1 python scripts/money_crosscheck.py     # включить посевные аккаунты в счёт

Если скрипт ещё не доехал деплоем — вставить содержимое файла в терминал как
`PYTHONPATH=/app python - <<'EOF' … EOF`.

ЗАЧЕМ. Сетка (`services/money_monthly.py`) собирает каждую строку из своего источника: журнал
`feature_usage` — с `USAGE_SINCE`, до него — боевые таблицы и события. Когда число на экране
выглядит неправдоподобно (2026-09-07: «Примерка образа» за сентябрь — 0), спорить нужно с сырыми
строками, а не с формулой. Здесь они и печатаются — все источники рядом, по одному окну.

ЧТО ИСКЛЮЧЕНО. Учётки CRM (`admin:*`) — всегда; посевные (`users.is_seed`) — если не задан
`SEED=1`. Ровно как в сетке. События `analytics_events` анонимны (D-60), их по человеку не
отфильтровать — они печатаются как есть, с пометкой.

КАК ЧИТАТЬ. Месяц — календарный по Москве (`created_at = 31.08 21:30 UTC` — это сентябрь).
«Образы вручную» считаются по дате СОЗДАНИЯ образа, а события прогона — по дате ПРОГОНА; если
столбцы расходятся — это не ошибка счёта, а разные вопросы (сетка с 2026-09-07 берёт события).
"""

# ruff: noqa: S608 — SQL собирается из ДВУХ фиксированных фрагментов (`excluded`: подзапрос по
# константам, выбираемый булевым SEED; `MONTH`: имя колонки из литерала). Пользовательского ввода в
# строках нет, все даты и списки едут bind-параметрами. Тот же довод, что у alembic в pyproject.

from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Корень проекта — в путь поиска модулей руками (см. `funnel_dump.py`): в образе проект скопирован
# папкой, и при запуске ФАЙЛОМ Python кладёт в sys.path[0] папку скрипта, а не /app. При вставке
# через heredoc `__file__` нет вовсе — тогда корень берём из окружения или `/app`.
_ROOT = (
    Path(__file__).resolve().parent.parent
    if "__file__" in globals()
    else Path(os.environ.get("APP_ROOT", "/app"))
)
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

TZ = "Europe/Moscow"
MSK = ZoneInfo(TZ)
MONTH = f"to_char(timezone('{TZ}', {{col}}), 'YYYY-MM')"

EVENT_TYPES = (
    "sms_sent",
    "vision_detect",
    "look_tryon_succeeded",
    "look_tryon_partial",
    "look_tryon_failed",
    "tryon_no_credits",
    "look_tryon_no_credits",
)


def _resolve_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from app.core.config import get_settings

        url = get_settings().database_url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _months(n: int, today: date) -> list[str]:
    first = today.replace(day=1)
    out: list[str] = []
    for i in range(n - 1, -1, -1):
        y, m = divmod(first.month - 1 - i, 12)
        out.append(f"{first.year + y:04d}-{m + 1:02d}")
    return out


def _start_utc(month: str) -> datetime:
    y, m = int(month[:4]), int(month[5:7])
    return datetime(y, m, 1, tzinfo=MSK).astimezone(UTC)


class Report:
    """Таблицы «строка × месяц» плоским текстом, колонки выровнены."""

    def __init__(self, months: list[str]) -> None:
        self.months = months
        self.width = 10

    def header(self, title: str) -> None:
        print()
        print(title)
        print("-" * len(title))
        print(f"{'':<44}" + "".join(f"{m:>{self.width}}" for m in self.months))

    def row(self, label: str, by_month: dict[str, Any]) -> None:
        cells = "".join(f"{str(by_month.get(m, 0)):>{self.width}}" for m in self.months)
        print(f"{label[:44]:<44}{cells}")


def _bucket(rows: list[Any]) -> dict[str, int]:
    return {str(m): int(n or 0) for m, n in rows}


async def main() -> None:
    months = int(os.environ.get("MONTHS", "6"))
    include_seed = os.environ.get("SEED", "") not in ("", "0")
    today = datetime.now(UTC).astimezone(MSK).date()
    window = _months(max(1, min(months, 24)), today)
    start = _start_utc(window[0])
    # Учётки CRM — всегда мимо; посев — по флагу. Тот же критерий, что у сетки (префикс номера).
    excluded = "SELECT id FROM users WHERE phone LIKE 'admin:%'" + (
        "" if include_seed else " OR is_seed IS TRUE"
    )
    p = {"start": start}
    engine = create_async_engine(_resolve_url())
    rep = Report(window)
    print(f"Сверка «Деньги → Фичи» · окно {window[0]}…{window[-1]} · МСК · сегодня {today}")
    print(f"посевные: {'включены' if include_seed else 'исключены'} · учётки CRM: исключены всегда")

    async with engine.connect() as conn:
        # ── (a) проходы модерации: по attempts[].at, без text_only; без at — по items.created_at
        items = (
            await conn.execute(
                text(
                    "SELECT moderation_meta, created_at, coalesce(array_length(photos, 1), 0) "
                    f"FROM items WHERE owner_id NOT IN ({excluded})"
                )
            )
        ).all()
        passes: dict[str, int] = {}
        passes_no_at: dict[str, int] = {}
        for meta, created_at, _photos in items:
            for a in (meta or {}).get("attempts") or []:
                if not isinstance(a, dict) or a.get("pass") == "text_only":
                    continue
                at = None
                raw = a.get("at")
                if isinstance(raw, str):
                    try:
                        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                    except ValueError:
                        at = None
                if at is None:
                    at = created_at
                    target = passes_no_at
                else:
                    target = passes
                if at.tzinfo is None:
                    at = at.replace(tzinfo=UTC)
                key = at.astimezone(MSK).strftime("%Y-%m")
                target[key] = target.get(key, 0) + 1
        rep.header("(a) Вещь в ленту — vision-проходы модерации (items.moderation_meta.attempts)")
        rep.row("проходов по attempts[].at", passes)
        rep.row("…из них без даты (по items.created_at)", passes_no_at)
        rep.row("всего проходов", {m: passes.get(m, 0) + passes_no_at.get(m, 0) for m in window})

        # ── (b) примерка из ленты: строки tryon_results
        m_col = MONTH.format(col="created_at")
        rows = (
            await conn.execute(
                text(
                    f"SELECT {m_col}, count(*) FROM tryon_results "
                    f"WHERE created_at >= :start AND user_id NOT IN ({excluded}) GROUP BY 1"
                ),
                p,
            )
        ).all()
        rep.header("(b) Примерка вещи из ленты — tryon_results")
        rep.row("результатов (строк)", _bucket(rows))

        # ── (c) образы вручную: daily_on IS NULL, по дате СОЗДАНИЯ образа
        m_look = MONTH.format(col="l.created_at")
        ok = (
            await conn.execute(
                text(
                    f"SELECT {m_look}, count(DISTINCT l.id), count(li.id) "
                    "FROM looks l LEFT JOIN look_items li ON li.look_id = l.id "
                    "WHERE l.daily_on IS NULL AND l.tryon_result_key IS NOT NULL "
                    f"AND l.created_at >= :start AND l.user_id NOT IN ({excluded}) GROUP BY 1"
                ),
                p,
            )
        ).all()
        failed = (
            await conn.execute(
                text(
                    f"SELECT {m_look}, count(*) FROM looks l "
                    "WHERE l.daily_on IS NULL AND l.tryon_result_key IS NULL "
                    "AND l.tryon_failed_slot IS NOT NULL "
                    f"AND l.created_at >= :start AND l.user_id NOT IN ({excluded}) GROUP BY 1"
                ),
                p,
            )
        ).all()
        rep.header("(c) Образы вручную (looks, daily_on IS NULL) — по дате СОЗДАНИЯ образа")
        rep.row("с кадром примерки (образов)", {str(m): int(n) for m, n, _ in ok})
        rep.row("…Σ вещей в них (look_items)", {str(m): int(k) for m, _, k in ok})
        rep.row("без кадра, с упавшим слотом", _bucket(failed))

        # ── (d) образы дня, живые (чистятся через 14 дней)
        daily = (
            await conn.execute(
                text(
                    f"SELECT {m_look}, count(DISTINCT l.id), "
                    "count(DISTINCT l.id) FILTER (WHERE l.tryon_result_key IS NOT NULL), "
                    "count(li.id) FILTER (WHERE l.tryon_result_key IS NOT NULL) "
                    "FROM looks l LEFT JOIN look_items li ON li.look_id = l.id "
                    "WHERE l.daily_on IS NOT NULL "
                    f"AND l.created_at >= :start AND l.user_id NOT IN ({excluded}) GROUP BY 1"
                ),
                p,
            )
        ).all()
        rep.header(
            "(d) Образы дня, ЖИВЫЕ строки (looks, daily_on IS NOT NULL; чистка через 14 дней)"
        )
        rep.row("образов дня (строк)", {str(m): int(n) for m, n, _, _ in daily})
        rep.row("…с кадром", {str(m): int(r) for m, _, r, _ in daily})
        rep.row("…Σ вещей в отрисованных", {str(m): int(k) for m, _, _, k in daily})

        # ── (e) гардероб: пэкшоты и свои вещи
        ward = (
            await conn.execute(
                text(
                    f"SELECT {m_col}, count(*) FILTER (WHERE bg_packshot IS TRUE), "
                    "count(*) FILTER (WHERE source_type = 'OWN'), count(*) "
                    "FROM wardrobe_items "
                    f"WHERE created_at >= :start AND user_id NOT IN ({excluded}) GROUP BY 1"
                ),
                p,
            )
        ).all()
        rep.header("(e) Вещь в гардероб — wardrobe_items (живые строки)")
        rep.row("с пэкшотом (bg_packshot)", {str(m): int(a) for m, a, _, _ in ward})
        rep.row("своих вещей (source_type = OWN)", {str(m): int(b) for m, _, b, _ in ward})
        rep.row("всего строк", {str(m): int(c) for m, _, _, c in ward})

        # ── (f) события (анонимные — без фильтра по людям)
        ev = (
            await conn.execute(
                text(
                    f"SELECT lower(event_type), {m_col}, count(*), "
                    "coalesce(sum((props->>'steps_done')::int), 0) "
                    "FROM analytics_events WHERE created_at >= :start "
                    "AND lower(event_type) = ANY(:types) GROUP BY 1, 2"
                ),
                {**p, "types": list(EVENT_TYPES)},
            )
        ).all()
        by_type: dict[str, dict[str, int]] = {}
        steps_by_type: dict[str, dict[str, int]] = {}
        for et, m, n, steps in ev:
            by_type.setdefault(str(et), {})[str(m)] = int(n)
            steps_by_type.setdefault(str(et), {})[str(m)] = int(steps)
        rep.header("(f) События analytics_events (анонимные: посев/CRM не вычесть)")
        for et in EVENT_TYPES:
            rep.row(et, by_type.get(et, {}))
            if et in ("look_tryon_succeeded", "look_tryon_partial"):
                rep.row(f"  …Σ steps_done ({et})", steps_by_type.get(et, {}))
        succ = steps_by_type.get("look_tryon_succeeded", {})
        part = steps_by_type.get("look_tryon_partial", {})
        part_n = by_type.get("look_tryon_partial", {})
        fail_n = by_type.get("look_tryon_failed", {})
        rep.row(
            "= вызовов fashn по цепочкам (ok + partial+1 + failed)",
            {
                m: succ.get(m, 0) + part.get(m, 0) + part_n.get(m, 0) + fail_n.get(m, 0)
                for m in window
            },
        )

        # ── (g) журнал расхода
        usage = (
            await conn.execute(
                text(
                    f"SELECT feature, {m_col}, count(*), coalesce(sum(calls), 0) "
                    "FROM feature_usage WHERE created_at >= :start "
                    f"AND (user_id IS NULL OR user_id NOT IN ({excluded})) GROUP BY 1, 2 ORDER BY 1"
                ),
                p,
            )
        ).all()
        rep.header("(g) Журнал feature_usage — строк / Σ calls (пишется с USAGE_SINCE)")
        feats = sorted({str(f) for f, *_ in usage})
        if not feats:
            print("  (пусто — журнал ещё не писался)")
        for f in feats:
            rep.row(f"{f} — строк", {str(m): int(n) for ff, m, n, _ in usage if ff == f})
            rep.row(f"{f} — Σ calls", {str(m): int(c) for ff, m, _, c in usage if ff == f})

        # ── (h) упёрлись: людей по фиче
        hits = (
            await conn.execute(
                text(
                    "SELECT feature, to_char(hit_on, 'YYYY-MM'), count(DISTINCT user_id) "
                    "FROM feature_quota_hits WHERE hit_on >= :day "
                    f"AND user_id NOT IN ({excluded}) GROUP BY 1, 2 ORDER BY 1"
                ),
                {"day": date(int(window[0][:4]), int(window[0][5:7]), 1)},
            )
        ).all()
        rep.header("(h) Упёрлись в лимит — feature_quota_hits, людей (DISTINCT user_id)")
        hit_feats = sorted({str(f) for f, *_ in hits})
        if not hit_feats:
            print("  (пусто)")
        for f in hit_feats:
            rep.row(f, {str(m): int(n) for ff, m, n in hits if ff == f})

        # ── (i) активные за месяц: тот же union, что у money_monthly._active_in_month
        active: dict[str, int] = {}
        for m in window:
            y, mo = int(m[:4]), int(m[5:7])
            nxt = date(y + (mo // 12), (mo % 12) + 1, 1)
            bounds = {"s": _start_utc(m), "e": _start_utc(f"{nxt.year:04d}-{nxt.month:02d}")}
            n = await conn.scalar(
                text(
                    "SELECT count(DISTINCT u.id) FROM users u WHERE u.id IN ("
                    "  SELECT owner_id FROM items WHERE created_at >= :s AND created_at < :e"
                    "  UNION SELECT user_id FROM tryon_results "
                    "    WHERE created_at >= :s AND created_at < :e"
                    "  UNION SELECT user_id FROM looks WHERE created_at >= :s AND created_at < :e"
                    "  UNION SELECT user_id FROM wardrobe_items "
                    "    WHERE created_at >= :s AND created_at < :e"
                    f") AND u.id NOT IN ({excluded})"
                ),
                bounds,
            )
            active[m] = int(n or 0)
        rep.header("(i) Активные за месяц (union: вещи, примерки, образы, гардероб)")
        rep.row("людей", active)

        # ── (j) постоянные и версия схемы
        print()
        print("(j) Постоянные расходы — fixed_costs")
        print("-----------------------------------")
        fixed = (
            await conn.execute(
                text(
                    "SELECT id, title, period, amount_rub, updated_at FROM fixed_costs ORDER BY id"
                )
            )
        ).all()
        if not fixed:
            print("  (пусто)")
        for fid, title, period, amount, upd in fixed:
            print(f"  #{fid:<3} {title[:40]:<40} {period:<8} {amount:>8} ₽   {upd:%Y-%m-%d %H:%M}Z")
        version = await conn.scalar(text("SELECT version_num FROM alembic_version"))
        print()
        print(f"alembic_version: {version}")
        print(
            "\nВ сетке «Примерка образа» до USAGE_SINCE = (f) «вызовов fashn по цепочкам», "
            "с неё — (g) tryon_look Σ calls; «Образ дня» — только (g) daily_look."
        )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
