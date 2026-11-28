"""raw/wordstat.json → tables.md + table1.csv, table2.csv, table3.csv.

    backend/.venv/bin/python docs/research/travel-photobook-wordstat-2026-11-28/build.py

Пометки «шум» по фразам таблицы 1 и маркеры шума для расширений — ручные, в NOISE_T1 и
NOISE_MARKERS ниже: поставлены после чтения выдачи, а не заранее.
"""

from __future__ import annotations

import csv
import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
D = json.loads((HERE / "raw" / "wordstat.json").read_text())

# фраза → (шум да/нет, комментарий). Заполняется по выдаче topRequests.
NOISE_T1: dict[str, tuple[str, str]] = json.loads((HERE / "noise_t1.json").read_text()) \
    if (HERE / "noise_t1.json").exists() else {}

# Подстрока в найденном запросе → причина шума (для таблицы 3).
NOISE_MARKERS: list[tuple[str, str]] = json.loads((HERE / "noise_markers.json").read_text()) \
    if (HERE / "noise_markers.json").exists() else []


def n(x) -> int:
    return int(x or 0)


def noise_of(q: str) -> str:
    ql = q.lower()
    for m, why in NOISE_MARKERS:
        if re.search(m, ql):
            return why
    return ""


def fmt(v) -> str:
    return "—" if v is None else f"{v:,}".replace(",", " ")


# ── Таблица 1 ──────────────────────────────────────────────────────────────────────────────
t1 = []
for p, c in D["cluster"].items():
    base = n(D["base"][p].get("totalCount"))
    ex = D["exact"].get(p)
    msk, spb, mob = D["msk"].get(p), D["spb"].get(p), D["mobile"].get(p)
    share = f"{round(100 * mob / base)} %" if (mob is not None and base) else ("—" if mob is None else "н/д")
    noise, comment = NOISE_T1.get(p, ("нет", ""))
    t1.append([c, p, base, ex, msk, spb, share, noise, comment])

hdr1 = ["кластер", "фраза", "базовая частотность (РФ)", "точная частотность (РФ)",
        "Москва+МО (база)", "СПб+ЛО (база)", "доля мобильных", "шум (да/нет)", "комментарий"]

# ── Таблица 2 ──────────────────────────────────────────────────────────────────────────────
dyn = D["dynamics"]
months = sorted({r["date"][:7] for rows in dyn.values() for r in rows})
ds = D.get("dynamics_set", {})
order = [ds.get("anchor", "фотокнига"), *ds.get("top10", []), *ds.get("cluster1_extra", [])]
t2 = []
gaps: list[str] = []
for p in order:
    if p not in dyn:
        continue
    by = {r["date"][:7]: n(r.get("count")) for r in dyn[p]}
    tag = " (якорь)" if p == ds.get("anchor") else (" (доп., кластер 1)" if p in ds.get("cluster1_extra", []) else "")
    cells = []
    for i, m in enumerate(months):
        v = by.get(m)
        prev = by.get(months[i - 1]) if i else None
        # API отдаёт месяц без count и без share. Ноль после сотен показов — дыра в данных.
        if v == 0 and prev and prev >= 100:
            v = "0 ⚠"
            gaps.append(f"{p}, {m}: API вернул пустой месяц (предыдущий {prev})")
        cells.append(v)
    t2.append([p + tag, *cells])
hdr2 = ["фраза", *months]

# ── Таблица 3 ──────────────────────────────────────────────────────────────────────────────
# Сверх двух самых частотных: в кластере 1 обе верхние фразы — «travel book» (бронирование) и
# «тревел бук», а ядро гипотезы — «фотокнига путешествие». Добавлена третьей, помечена.
EXTRA_T3 = {"1. Фотокнига о поездке": ["фотокнига путешествие"]}
t3 = []
top2 = {}
for c in dict.fromkeys(D["cluster"].values()):
    ps = [p for p, cc in D["cluster"].items() if cc == c]
    top2[c] = sorted(ps, key=lambda p: -n(D["base"][p].get("totalCount")))[:2] + EXTRA_T3.get(c, [])
    for p in top2[c]:
        res = D["base"][p]
        for kind, key in (("что ещё ищут", "results"), ("похожие", "associations")):
            rows = res.get(key, [])
            if key == "results":  # первая строка «что ещё ищут» — сама фраза, её не повторяем
                rows = [r for r in rows if r["phrase"] != p]
            for r in rows[:20]:
                src = p + (" (доп.)" if p in EXTRA_T3.get(c, []) else "")
                t3.append([c, src, r["phrase"], n(r["count"]), kind, noise_of(r["phrase"])])
hdr3 = ["кластер", "исходная фраза", "найденный запрос", "частотность", "тип", "шум"]

# ── Новые формулировки: отобраны вручную (new_phrases.json), частоты берутся из выдачи ────
seen: dict[str, tuple[int, str]] = {}
for p, res in D["base"].items():
    for key, label in (("results", ""), ("associations", ", похожие")):
        for r in res.get(key, []):
            if n(r["count"]) > seen.get(r["phrase"], (-1, ""))[0]:
                seen[r["phrase"]] = (n(r["count"]), p + label)
new_rows = []
for group, q, note in json.loads((HERE / "new_phrases.json").read_text()):
    if q not in seen:
        raise SystemExit(f"нет в выдаче: {q}")
    c, src = seen[q]
    new_rows.append([group, q, c, src, note])


# ── Вывод ──────────────────────────────────────────────────────────────────────────────────
def write_csv(name, hdr, rows):
    with open(HERE / name, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(hdr)
        w.writerows([[("" if v is None else v) for v in r] for r in rows])


write_csv("table1.csv", hdr1, t1)
write_csv("table2.csv", hdr2, t2)
write_csv("table3.csv", hdr3, t3)
write_csv("new_phrases.csv", ["группа", "запрос", "частотность", "пришёл из фразы", "пометка"], new_rows)


def md(hdr, rows, num_from=2):
    def numeric(i):  # колонка, где только числа и пропуски, — вправо
        return i >= num_from and all(isinstance(r[i], int) or r[i] is None or r[i] == "0 ⚠" for r in rows)
    out = ["| " + " | ".join(hdr) + " |", "|" + "|".join("---:" if numeric(i) else "---" for i in range(len(hdr))) + "|"]
    for r in rows:
        out.append("| " + " | ".join(fmt(v) if isinstance(v, int) or v is None else str(v) for v in r) + " |")
    return "\n".join(out)


(HERE / "raw" / "tables_body.json").write_text(json.dumps({
    "months": months, "top2": top2, "n_t3": len(t3), "n_new": len(new_rows)}, ensure_ascii=False))

parts = [
    "# Вордстат: фотокнига о поездке, дневник и трекер",
    "",
    f"Снято {D['pulled_at']}, Wordstat API (Yandex Search API). Частотность — запросы за последние 30 дней.",
    "",
    "## Таблица 1. Все фразы",
    "",
    md(hdr1, [[*r[:6], r[6], r[7], r[8]] for r in t1]),
    "",
    "## Таблица 2. Динамика по месяцам, вся Россия, базовая частотность",
    "",
    md(hdr2, t2, 1),
    "",
    "## Таблица 3. Расширения (две самые частотные фразы каждого кластера, топ-20)",
    "",
    md(hdr3, t3, 3),
    "",
    "## Формулировки не из списка, но про фотокнигу или дневник поездки",
    "",
    md(["группа", "запрос", "частотность", "пришёл из фразы", "пометка"], new_rows, 2),
    "",
    "## Как снято и что было недоступно",
    "",
    f"- Дата снятия: {D['pulled_at']}. Источник — Wordstat API (Yandex Search API), не веб-интерфейс; "
    "цифры могут немного расходиться с wordstat.yandex.ru. Пример: для «фотокнига путешествие» отчёт "
    "по регионам даёт Россию 445, а топ запросов — 476.",
    "- Таблицы 1 и 3 — число запросов за последние 30 дней. Таблица 2 — полные месяцы "
    f"{months[0]} … {months[-1]} (24 месяца); ноябрь 2026 не закончился и не взят.",
    "- Точная частотность — фраза в кавычках со «!» перед каждым словом, включая предлоги "
    "(\"!фотокнига !из !путешествия\").",
    "- Регионы: Москва и Московская область (id 1), Санкт-Петербург и Ленинградская область (id 10174).",
    "- Доля мобильных = (телефоны + планшеты) / все устройства, по России. Снята для кластеров 1 и 3; "
    "у фраз с 1–4 показами доля ничего не значит.",
    "- Динамика: десять самых частотных фраз кластеров 1–3 без «фотокнига» и сама «фотокнига» как якорь. "
    "Из кластера 1 в десятку попали только «travel book» и «тревел бук», поэтому добавлены ещё три "
    "его верхние фразы с пометкой «доп.».",
    "- В таблице 3 к кластеру 1 добавлена «фотокнига путешествие» (доп.): обе верхние фразы кластера — "
    "«travel book» (в основном бронирование) и «тревел бук».",
    "- Нули и пустые ответы: «книга о путешествии своими фото», «поларстепс», «polarsteps на русском», "
    "«polarsteps аналог», «findpenguins», «что сделать с фото из отпуска», «распечатать фото из отпуска» — "
    "0 показов. У редких фраз Вордстат не раскрывает «что ещё ищут» и «похожие» "
    "(«что подарить после путешествия» 37 — обе колонки пустые, «записать маршрут поездки» 79 — одна строка).",
    "- «Похожие запросы» API отдаёт не всегда по 20 строк: у части фраз 11–17.",
    "- «фотобука»: Вордстат приводит её к «фотобук», бренд в базовой частотности не выделяется; "
    "точная частотность «!фотобука» — отдельная цифра в таблице 1.",
    *[f"- Динамика: {g}." for g in gaps],
    "- «фотокнига из путешествия»: ноябрь 2024 — февраль 2025 пустые (у фразы с десятками показов похоже "
    "на настоящий ноль).",
    "",
]
(HERE / "tables.md").write_text("\n".join(parts))
print("t1", len(t1), "t2", len(t2), "x", len(months), "мес", "t3", len(t3), "new", len(new_rows))
