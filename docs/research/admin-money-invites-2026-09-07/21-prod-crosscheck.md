# 21 · Сверка сетки «Деньги → Фичи» с продом и базой (2026-09-07, вечер)

Задача владельца: проверить числа, которые админ видит в новой сетке «Деньги → Фичи» на ПРОДЕ,
против базы, и починить найденный баг. Токен и персональные данные в этом документе не
приводятся; сырые ответы прода лежат в скретчпаде сессии (`prod/*.json`), в репозиторий не едут.

**Коротко.** Числа на экране совпадают с тем, что отдаёт прод-API, один в один. Гипотеза «1–7
сентября берутся из пустого журнала вместо боевых таблиц» **не подтвердилась**: граница
`USAGE_SINCE` в коде применяется по дню (`created_at < 2026-09-08`), и тест на образ, созданный
03.09, проходит и на старом коде. Ноль в «Примерке образа» за сентябрь — от другого: источник до
границы брал **дату создания образа и текущий состав `look_items`**, а не прогоны. На проде за
1–7 сентября было **7 прогонов цепочки и 17 вызовов fashn (≈ 110 ₽)** — это рендеры образа дня
одного человека, по одному в день; сетка их не видела ни в «Примерке образа» (образы созданы в
августе / это образы дня), ни в «Образе дня» (журнал с 08.09, а `no_data_before` — месяц, и
сентябрь показывался нулём). Оба места починены, покрыты тестами, добавлен скрипт сверки.

---

## 1. Что сверяли

`GET` с супер-админским токеном к `https://api.swapswap.ru`, все — **200**:

| Ручка | Что внутри |
| --- | --- |
| `/admin/money/features?months=12` | сетка «Фичи», 12 месяцев, без посевных |
| `/admin/money/features?months=12&seed=true` | то же с посевными — **числа не отличаются** (посевные не пользуются фичами) |
| `/admin/money/summary` | сводка за последний завершённый месяц (август) |
| `/admin/money/summary?month=2026-09` | сводка за текущий (partial) |
| `/admin/money/fixed-costs` | 2 строки: Timeweb 2242 ₽ + VDS KZ 600 ₽ = 2842 ₽/мес |
| `/admin/money/hours` | пусто (строк ещё нет) |
| `/admin/analytics/money?limit=200` | старый отчёт по людям (30 дней) |
| `/admin/analytics/summary`, `/admin/analytics/audience` | DAU/WAU, аудитория |
| `/admin/analytics/events?event_type=look_tryon_*` | **события прогона цепочки образа — ключевая улика** |
| `/admin/analytics/daily-looks?days=20` | живые образы дня |

Прод отдаёт поля `estimate_before`, `daily_look_waste`, `quota_hits_events` — то есть крутит ту же
версию `money_monthly.py`, что лежит в дереве (последний коммит по файлу `d32c485`); расхождений
«код в репо ≠ код на проде» нет.

## 2. Сетка на проде vs скриншот владельца

Строка «Расход, ₽» (`rates.fashn_call_rub = 6.4561`, `sms_rub = 1.89`, `neuro_pass_rub_est = 1.1879`):

| Фича | июл (API) | авг (API) | сен (API) | Скриншот | Сходится |
| --- | --- | --- | --- | --- | --- |
| Вещь в ленту | 12,95 (18 проходов) | 129,02 (164) | 5,70 (5) | 12,95 / 129 / 5,70 | да |
| Вещь в гардероб | null | null | 0,00 (0) | «нет данных до сентября ’26», сен 0,00 | да |
| Определить вещь по фото | ≈ 0,00 (0) | ≈ 58,58 (166) | ≈ 3,53 (10) | ≈58,58 / ≈3,53 | да |
| Примерка вещи из ленты | 0,00 | 129,12 (20) | 19,37 (3) | 129 / 19,37 | да |
| **Примерка образа** | 0,00 | **45,19 (7)** | **0,00 (0)** | 45,19 / 0,00 | да — и это баг |
| Образ дня | null | null | 0,00 (0) | «нет данных до сентября», сен 0,00 | да — и это баг |
| Код входа | 75,60 (40) | 487,62 (258) | 68,04 (36) | 75,60 / 488 / 68,04 | да |
| Итого | 88,55 | 849,54 | 96,64 | | |
| Активных | 4 | 26 | 8 | | |

Сводка за август: постоянные 2842, переменные 849,54, всего 3691,54, на активного 141,98, топ —
«Код входа» 57,4 %. За сентябрь (partial): переменные 96,64, активных 8.

## 3. Разбор нуля в «Примерке образа»

### 3.1 Гипотеза про границу — опровергнута

`_wardrobe_add_by_month`, `_detect_by_month`, `_tryon_feed_by_month`, `_tryon_look_by_month`
(`backend/app/services/money_monthly.py:269–410` до правки) все режут боевые таблицы условием
`created_at < _since_utc(USAGE_SINCE)` — по **дню** 2026-09-08 00:00 МСК — и журнал условием
`created_at >= since`, а потом складывают через `_merge`. Строка `looks`, созданная 03.09, попадала
в сентябрь и на старом коде. `daily_look` — единственная, у кого до границы источника нет вовсе
(только журнал), и это по тех-плану 06 §2.2.

### 3.2 Настоящая причина: считали образы, а не прогоны

События прогона цепочки (`workers/look_tryon.py:453–457`, по одному на прогон, `props.steps_done`):

| День МСК | `look_tryon_succeeded` | шагов (= вызовов fashn) |
| --- | --- | --- |
| 30.07 | 1 | 2 |
| 01.08 | 2 | 2 + 2 |
| 12.08 | 1 | 1 |
| 27.08 … 31.08 | 8 (по 1–2 в день) | 16 |
| **01.09 … 07.09** | **7 (ровно по одному в день)** | **3, 3, 2, 2, 2, 2, 3 = 17** |

`look_tryon_partial` / `look_tryon_failed` на проде — 0. Итого по датам прогона: июль 2, август
21, сентябрь 17 вызовов. `/admin/analytics/daily-looks` показывает у того же человека образ дня
на каждый день 27.08–07.09 (3–4 вещи, цепочка режется капом) — то есть **всё с 27.08 — это
рендеры образа дня**, а 7 вызовов до 25.08 — ручные прогоны. Старая сетка давала ровно 7 в
августе: `count(look_items)` по образам с кадром, по дате **создания** образа, `daily_on IS NULL`.
Она физически не могла увидеть ни повторный прогон того же образа (строка держит только последний
кадр), ни прогон сентября на августовском образе, ни образы дня (исключены условием, а журнал ещё
не писался, и их строки к тому же чистятся через 14 дней).

### 3.3 Второй баг — «0» там, где «не считали» (QA F-2 из 12-qa-verdict)

`no_data_before` у `daily_look` был `"2026-09"`, у `wardrobe_add` — `"2026-09"`, а счётчики
включаются **внутри** сентября (08.09 и 07.09). Сентябрь показывался числом `0,00` — и читался как
«было ноль», хотя за 1–7 сентября образ дня сжёг ≈ 110 ₽, а пэкшоты D-135 (с 04.09) не
помечались до D-136. Это нарушение правила 3 из докстринга модуля (`null ≠ 0`); QA предупреждал
об этом в F-2 («гранулярность — месяц, так что только сентябрь»). Подпись «нет данных до сентября
’26» на экране — следствие того же: фронт (`MonthGrid.vue:85–89`) умеет печатать «нет данных с
08.09.2026», если бэк отдаст полную дату, — бэк отдавал месяц.

## 4. Что поправлено (файл : строки — по новому дереву)

`backend/app/services/money_monthly.py`:

1. **`_look_runs_by_month` (новая) + `_tryon_look_by_month`** (~:388–421). До `USAGE_SINCE`
   «Примерка образа» = Σ вызовов по **событиям прогона**, бакет — дата прогона:
   `look_tryon_succeeded → steps_done`, `look_tryon_partial → steps_done + 1` (упавший у провайдера
   шаг оплачен, 06 §2.6), `look_tryon_failed → 1` (нижняя граница, как в `money.report()`).
   С границы — журнал `feature_usage(tryon_look)`, как было. Константа `LOOK_RUN_EVENTS` (~:113–120).
   `LookItem` из модуля больше не нужен — импорт снят.
2. **`_has_data`** (~:558): `no_data_before` может быть полной датой; сравнение по месяцу
   (`month >= no_data_before[:7]`) — месяц с границей внутри считается «с данными».
3. **`units` / `estimate_before`** (~:608–662): `wardrobe_add.no_data_before = "2026-09-07"`,
   `daily_look.no_data_before = "2026-09-08"` (полные даты → фронт печатает «нет данных с
   07.09.2026» / «…с 08.09.2026»); `estimate_before` теперь у четырёх строк — `detect`,
   `tryon_look`, `daily_look` (все `2026-09-08`) и `wardrobe_add` (`2026-09-07`). Фронт по этой
   дате ставит «≈» на месяцы до неё и на месяц, куда она попадает не 1-м числом (`MonthGrid.vue:73–78`)
   — сентябрь у этих строк помечен смешанным, а не показан голым нулём. Подписи (`note`)
   переписаны: у «Примерки образа» сказано, что до 08.09 в неё входят рендеры образа дня
   (события их не различают с 25.08), у «Образа дня» — где искать его рендеры до границы.
4. Докстринг у `USAGE_SINCE` (~:52–61) — правило «граница — день, не месяц» записано словами.

**Фронт править не нужно**: `FeaturesTab.vue:60` прокидывает `no_data_before` как есть,
`MonthGrid` уже различает `YYYY-MM` и `YYYY-MM-DD` (это отмечено в 11-fe-m-report §4).

**Что изменится на экране после выката** (по событиям прода на вечер 07.09):

| Строка | было июл / авг / сен | станет |
| --- | --- | --- |
| Примерка образа | 0,00 / 45,19 / 0,00 | ≈ 12,91 (2) / ≈ 135,58 (21) / ≈ 109,75 (17) |
| Образ дня | — / — / 0,00 | «нет данных с 08.09.2026» / то же / ≈ 0,00 (журнал с 08.09) |
| Вещь в гардероб | — / — / 0,00 | «нет данных с 07.09.2026» / то же / ≈ 0,00 |
| Итого | 88,55 / 849,54 / 96,64 | 101,46 / 939,93 / 206,39 |

Цифры «Примерки образа» до 25.08 (2 + 5 = 7 вызовов) сходятся со старым счётом по `look_items`
(7) — расходится только раскладка по месяцам (по дате прогона, а не создания образа) и всё,
что после 25.08.

**Ограничение, которое остаётся и записано в `note`:** с 25.08 до 08.09 события не различают
образ дня и ручную примерку, поэтому за этот отрезок рендеры образа дня сидят внутри «Примерки
образа». Точный раздельный счёт — только по журналу, с 08.09. Разделять по живым строкам образов
дня я не стал сознательно: они чистятся через 14 дней, и число «худело» бы задним числом (ревью
14 W-4 — ровно та причина, по которой заведён журнал).

Не трогал (той же природы, F-2, но не про деньги): гейты `quota_hits_users` и «впустую» — по
месяцу (`m < usage_month`), в сентябре покажут `0` людей за 1–7 сентября.

## 5. Тесты и проверки

`backend/tests/test_money_monthly.py` — два новых теста в `TestFeaturesGrid`, правки в трёх старых:

- `test_примерка_образа_до_границы_по_дате_прогона_а_не_создания_образа` — образ создан 05.08,
  прогнан 05.08 и **повторно 03.09**; образ создан 03.09 и прогнан в тот же день; `partial` 05.09;
  `failed` 20.08; событие после границы (10.09) — мимо, журнал 10.09 — считается. Ожидание
  `[3, 10]`; на старом коде — `[2, 6]` (состав образов вместо прогонов). Сценарий из задания
  (образ 03.09 при пустом журнале, сегодня 07.09) — внутри.
- `test_граница_внутри_месяца_помечена_смешанным_а_не_нулём` — `_has_data("2026-09",
  "2026-09-08") is True`, полные даты в `no_data_before`, `estimate_before` у четырёх строк,
  подписи говорят, куда делись рендеры образа дня.
- Обновлены ожидания в `test_null_до_инструментовки` и
  `test_детект_до_инструментовки_оценка_по_добавленным_вещам`.

```
TEST_DATABASE_URL=postgresql+asyncpg://bob@localhost:5432/swap_test_money REDIS_URL=redis://localhost:6379/2 \
  uv run pytest tests/test_money_monthly.py -q           → 28 passed
  (+ tests/test_epic_edges.py, сводка на границе месяца) → 36 passed
uv run ruff check app tests scripts/money_crosscheck.py   → All checks passed
uv run ruff format --check …                              → already formatted
uv run mypy app                                           → Success: no issues found in 199 source files
```

Перед выкатом — `./scripts/preflight.sh --backend` (HARD RULE #4), запускает владелец.
Изменение меняет числа в админском отчёте, а не экономику баллов; если владелец хочет
формального BA-пересмотра тех-плана 06 §2.2 (источник `tryon_look` — события вместо `looks`),
это отдельный вызов, здесь — багфикс с записанным обоснованием.

## 6. Скрипт сверки: `backend/scripts/money_crosscheck.py`

Только чтение. Печатает по календарным месяцам МСК за последние 6 месяцев (`MONTHS=…`), без
посевных и учёток CRM (`SEED=1` — включить посевные): (a) проходы модерации из
`items.moderation_meta.attempts` (без `text_only`, по `at`, без `at` — по `items.created_at`),
(b) `tryon_results`, (c) образы вручную (`daily_on IS NULL AND tryon_result_key IS NOT NULL`) +
Σ `look_items` + без кадра с упавшим слотом, (d) живые образы дня, (e) `wardrobe_items` с
`bg_packshot` и своих (OWN), (f) события `sms_sent`, `vision_detect`, `look_tryon_succeeded`
(+ Σ `steps_done`), `look_tryon_partial`, `look_tryon_failed`, `tryon_no_credits`,
`look_tryon_no_credits` и итоговая строка «вызовов fashn по цепочкам», (g) `feature_usage` по
фичам (строк / Σ calls), (h) `feature_quota_hits` людей по фиче, (i) активные за месяц тем же
union'ом, что `_active_in_month`, (j) `fixed_costs` и `alembic_version`.

Лежит в `backend/scripts/` (не в корневом `scripts/`): именно эту папку `backend/Dockerfile:23`
копирует в образ (`COPY scripts ./scripts`), так что со следующим деплоем он окажется в
контейнере как `/app/scripts/money_crosscheck.py`.

**Как запустить в Coolify**: ресурс `backend` → `Terminal` →

```
python scripts/money_crosscheck.py
```

Пока скрипт не доехал деплоем — вставить целиком (heredoc, `PYTHONPATH=/app` обязателен, иначе
`No module named 'app'`):

```
PYTHONPATH=/app python - <<'PYEOF'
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
PYEOF
```

Что смотреть в выводе на проде: строка «= вызовов fashn по цепочкам» в (f) должна дать
июл 2 / авг 21 / сен 17 — это то, что станет «Примеркой образа» после выката; (c) даст 7 за
август — то, что сетка показывает сейчас; (d) — образы дня по дням 27.08–07.09; **(g) на 07.09
должно быть пусто**, а с 09.09 — уже нет: если через день после `USAGE_SINCE` журнал по-прежнему
пуст, значит воркер выкачен без `_record_usage` (Coolify собирает backend и worker раздельно —
см. заметку про разъезд конфигов), и сетка с 08.09 будет занижать всё, что считает по журналу.

**Проверка на dev-базе** (`DATABASE_URL=postgresql+asyncpg://bob@localhost:5432/swap`,
`uv run python scripts/money_crosscheck.py`, а также через `python - < файл` без `__file__`, как
при вставке): отработал, 11 таблиц, `alembic_version: c4d5e6f7a8b9`; на деве события цепочек
(f) дают 10 / 76 / 12 вызовов при (c) 4 вещах в двух образах августа — та же картина «прогоны ≠
состав образов», что на проде.

## 7. Изменённые файлы

- `backend/app/services/money_monthly.py` — источник `tryon_look` до границы, `_has_data`, даты
  `no_data_before`/`estimate_before`, подписи.
- `backend/tests/test_money_monthly.py` — 2 новых теста, 3 обновлённых ожидания, докстринг п. 7.
- `backend/scripts/money_crosscheck.py` — новый, только чтение.
- `docs/research/admin-money-invites-2026-09-07/21-prod-crosscheck.md` — этот документ.

Git не трогался (без stash/checkout/commit); файлы другой сессии (pickup/acquisition) не
затронуты.
