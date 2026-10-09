"""Недельный сбор внешних сигналов моды (§17.3, D-181) и сборка трендов после него.

Крон `fashion_trends_tick` идёт каждый час ночи на понедельник по Москве (00:39–08:39 МСК). Один
тик:

1. **Wordstat** — до `WORDSTAT_CALLS_PER_TICK` заданий «фраза × регион» (квота 100 в час на все
   методы). Сделанные за неделю задания копятся в `fashion_source_runs.progress`, следующий тик
   продолжает с места. Нет истории у фразы — берём 2 года (сравнение с прошлым годом), иначе
   добираем последние недели. 429 — тик заканчивает Wordstat, продолжит через час; 401/403 —
   источник в `error` до следующей недели; сеть и 5xx — задание повторится в следующем тике;
2. **DataForSEO** — задания «база + 4 фразы × страна», так же с прогрессом; каждый раз 2 года
   (шкала Google Trends своя у каждого запроса, ряды перезаписываются целиком);
3. **сборка** (`service.build_week`) — всегда, из того, что уже собрано: тренды недели
   становятся точнее с каждым часом, а пропавший источник просто отсутствует.

Ключи не логируются: в лог и в статус — только коды причин (`http_429`, `transport:ReadTimeout`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.fashion import FashionSignalPoint, FashionSourceRun
from app.services.fashion import clients, service, vocab

_log = logging.getLogger("swap.fashion.collect")

#: Квота Wordstat 100 запросов в час на все методы — оставляем запас на ручную проверку.
WORDSTAT_CALLS_PER_TICK = 90
#: DataForSEO live отвечает секунды; столько задач за тик укладывается в бюджет тика.
DATAFORSEO_TASKS_PER_TICK = 120
#: Бюджет времени одного тика (таймаут задачи ARQ — с запасом сверху, `workers/fashion.py`).
TICK_BUDGET_SEC = 40 * 60
#: Глубина первой выгрузки: 2 года (§17.3), потом добор с перекрытием.
HISTORY_WEEKS = 104
OVERLAP_WEEKS = 3

monotonic: Callable[[], float] = time.monotonic


async def _progress(session: AsyncSession, source: str, week: date) -> dict[str, Any]:
    run = await session.get(FashionSourceRun, source)
    if run is None or run.week != week or not isinstance(run.progress, dict):
        return {"done": [], "complete": False, "halted": False}
    return {
        "done": list(run.progress.get("done") or []),
        "complete": bool(run.progress.get("complete")),
        # 401/402/403 гасят источник до следующей недели (tester M1): следующие тики не идут
        # к заблокированной или неоплаченной учётке.
        "halted": bool(run.progress.get("halted")),
    }


def wordstat_jobs(phrases: list[Any]) -> list[tuple[str, str]]:
    """(регион, фраза) для всех включённых фраз и их баз, без повторов, в стабильном порядке."""
    words: list[str] = []
    for p in phrases:
        for w in (p.baseline_ru, p.phrase_ru):
            if w and w not in words:
                words.append(w)
    return [(region, w) for w in words for region in vocab.WORDSTAT_REGIONS.values()]


def dataforseo_jobs(
    phrases: list[Any], countries: list[str]
) -> list[tuple[str, str, str | None, list[str]]]:
    """(id задания, страна, база, фразы): по базе категории и стране — база + до 4 фраз в одной
    шкале; у фраз без известной базы — по 5 без базы."""
    groups: dict[str, list[Any]] = {}
    for p in phrases:
        groups.setdefault(p.baseline_ru or "", []).append(p)
    out: list[tuple[str, str, str | None, list[str]]] = []
    for country in countries:
        for base_ru in sorted(groups):
            words = [
                g[country]
                for p in groups[base_ru]
                if isinstance((g := p.phrases_global or {}), dict) and g.get(country)
            ]
            words = list(dict.fromkeys(words))
            base = vocab.GLOBAL_BASELINES.get(base_ru, {}).get(country)
            size = clients.DATAFORSEO_MAX_KEYWORDS - (1 if base else 0)
            for i in range(0, len(words), size):
                out.append((f"{country}:{base_ru}:{i // size}", country, base, words[i : i + size]))
    return out


async def _last_week(session: AsyncSession, source: str, key: str, geo: str) -> date | None:
    got: date | None = await session.scalar(
        select(func.max(FashionSignalPoint.week)).where(
            FashionSignalPoint.source == source,
            FashionSignalPoint.key == key,
            FashionSignalPoint.geo == geo,
        )
    )
    return got


async def collect_wordstat(
    session: AsyncSession, s: Settings, *, now: datetime, deadline: float
) -> str:
    week = service.current_week(now)
    last = service.last_full_week(now)
    if not s.fashion_trends_enabled:
        await service.set_run(session, "wordstat", service.STATUS_DISABLED, None, now=now)
        return "disabled"
    if not clients.wordstat_configured(s):
        await service.set_run(session, "wordstat", service.STATUS_NO_KEY, None, now=now)
        return "no_key"
    prog = await _progress(session, "wordstat", week)
    if prog["complete"]:
        return "complete"
    if prog["halted"]:
        return "halted"
    # Статус «идёт сбор» сразу: итог источника пишется только в конце прохода, а он длится
    # минуты (DataForSEO идёт после Wordstat).
    await service.set_run(session, "wordstat", service.STATUS_RUNNING, None, now=now)
    await session.commit()
    done: set[str] = set(prog["done"])
    jobs = wordstat_jobs(await service._phrases(session))
    calls = failed = 0
    halted = False
    status, message = service.STATUS_OK, None
    for region, phrase in jobs:
        job_id = f"{region}:{phrase}"
        if job_id in done:
            continue
        if calls >= WORDSTAT_CALLS_PER_TICK or monotonic() > deadline:
            break
        prev = await _last_week(session, "wordstat", phrase, region)
        start = (
            prev - timedelta(weeks=OVERLAP_WEEKS)
            if prev is not None
            else last - timedelta(weeks=HISTORY_WEEKS)
        )
        if calls:
            await clients.sleep(clients.WORDSTAT_PAUSE_SEC)
        calls += 1
        try:
            series = await clients.wordstat_dynamics(s, phrase, region, start, last)
        except clients.RateLimited:
            message = "квота Wordstat, продолжу в следующий час"
            break
        except clients.AuthFailed as exc:
            status, message, halted = service.STATUS_ERROR, exc.code, True
            _log.warning("fashion wordstat: auth failed (%s)", exc.code)
            break
        except clients.SourceError as exc:
            failed += 1
            message = exc.code
            continue
        series = {w: v for w, v in series.items() if w <= last}
        await service.upsert_points(session, "wordstat", phrase, region, series)
        done.add(job_id)
    complete = all(f"{r}:{p}" in done for r, p in jobs)
    if status == service.STATUS_OK and calls and failed == calls:
        # Ни одного удачного запроса за тик — ошибка, а не «ок» (tester L1: так проявится
        # неверный формат дат на первом живом прогоне).
        status = service.STATUS_ERROR
    if status == service.STATUS_OK:
        if complete:
            message = None if not failed else message
        elif message is None:
            message = f"собрано {len(done)} из {len(jobs)}, продолжу в следующий час"
    await service.set_run(
        session,
        "wordstat",
        status,
        message,
        now=now,
        week=week,
        progress={"done": sorted(done), "complete": complete, "halted": halted},
    )
    await session.commit()
    _log.info(
        "fashion wordstat: calls=%d failed=%d done=%d/%d", calls, failed, len(done), len(jobs)
    )
    return status


async def collect_dataforseo(
    session: AsyncSession, s: Settings, *, now: datetime, deadline: float
) -> str:
    week = service.current_week(now)
    last = service.last_full_week(now)
    if not s.fashion_trends_enabled:
        await service.set_run(session, "dataforseo", service.STATUS_DISABLED, None, now=now)
        return "disabled"
    if not clients.dataforseo_configured(s):
        await service.set_run(session, "dataforseo", service.STATUS_NO_KEY, None, now=now)
        return "no_key"
    prog = await _progress(session, "dataforseo", week)
    if prog["complete"]:
        return "complete"
    if prog["halted"]:
        return "halted"
    # Статус «идёт сбор» сразу: итог источника пишется только в конце прохода, а он длится
    # минуты (DataForSEO идёт после Wordstat).
    await service.set_run(session, "dataforseo", service.STATUS_RUNNING, None, now=now)
    await session.commit()
    done: set[str] = set(prog["done"])
    jobs = dataforseo_jobs(
        await service._phrases(session), vocab.countries(s.fashion_global_countries)
    )
    calls = failed = 0
    halted = False
    status, message = service.STATUS_OK, None
    start = last - timedelta(weeks=HISTORY_WEEKS)
    end = last + timedelta(days=6)
    for job_id, country, base, words in jobs:
        if job_id in done:
            continue
        if calls >= DATAFORSEO_TASKS_PER_TICK or monotonic() > deadline:
            break
        calls += 1
        try:
            got = await clients.dataforseo_explore(
                s, ([base] if base else []) + words, vocab.DATAFORSEO_LOCATIONS[country], start, end
            )
        except clients.RateLimited:
            message = "лимит DataForSEO, продолжу в следующий час"
            break
        except clients.AuthFailed as exc:
            status, message, halted = service.STATUS_ERROR, exc.code, True
            _log.warning("fashion dataforseo: auth failed (%s)", exc.code)
            break
        except clients.SourceError as exc:
            failed += 1
            message = exc.code
            continue
        base_series = {w: v for w, v in got.get(base, {}).items() if w <= last} if base else {}
        for word in words:
            series = {w: v for w, v in got.get(word, {}).items() if w <= last}
            await service.upsert_points(session, "dataforseo", word, country, series)
            if base:
                await service.upsert_points(
                    session, "dataforseo", service.dfs_base_key(base, word), country, base_series
                )
        done.add(job_id)
    complete = all(j[0] in done for j in jobs)
    if status == service.STATUS_OK and calls and failed == calls:
        status = service.STATUS_ERROR
    if status == service.STATUS_OK and not complete and message is None:
        message = f"собрано {len(done)} из {len(jobs)}, продолжу в следующий час"
    await service.set_run(
        session,
        "dataforseo",
        status,
        message,
        now=now,
        week=week,
        progress={"done": sorted(done), "complete": complete, "halted": halted},
    )
    await session.commit()
    _log.info(
        "fashion dataforseo: calls=%d failed=%d done=%d/%d", calls, failed, len(done), len(jobs)
    )
    return status


async def tick(
    sm: async_sessionmaker[AsyncSession], s: Settings, *, now: datetime
) -> dict[str, str]:
    """Один час сбора и сборка. Выключен флаг — только статусы `disabled`, без запросов."""
    deadline = monotonic() + TICK_BUDGET_SEC
    out: dict[str, str] = {}
    async with sm() as session:
        out["wordstat"] = await collect_wordstat(session, s, now=now, deadline=deadline)
        out["dataforseo"] = await collect_dataforseo(session, s, now=now, deadline=deadline)
        if not s.fashion_trends_enabled:
            await session.commit()
            out["build"] = "disabled"
            return out
        # Неделя уже собрана (или источник погашен, или без ключа) и в этот час никто не ходил
        # наружу — пересобирать нечего: тик каждый час, а сборка недели одна.
        idle = {"complete", "halted", "no_key", "disabled"}
        week_row = await service.latest_trend(session, now)
        if (
            out["wordstat"] in idle
            and out["dataforseo"] in idle
            and week_row is not None
            and week_row.week == service.current_week(now)
        ):
            out["build"] = "skipped"
            return out
        await service.build_week(session, s, now=now)
        await session.commit()
        out["build"] = "ok"
    return out
