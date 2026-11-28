"""raw/wordstat.json → tables.md + table1.csv, table2.csv, table3.csv.

    backend/.venv/bin/python docs/research/photobook-positioning-wordstat-2026-11-28/build.py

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
# Доп. динамика (pull_extra.py): сезонные и ядро кластеров, не попавшие в 12 самых частотных.
_extra_path = HERE / "raw" / "dynamics_extra.json"
EXTRA_DYN = json.loads(_extra_path.read_text()) if _extra_path.exists() else {}
for _p, _v in EXTRA_DYN.items():
    if _p not in dyn:
        dyn[_p] = _v["results"]
        order.append(_p)
t2 = []
gaps: list[str] = []
for p in order:
    if p not in dyn:
        continue
    by = {r["date"][:7]: n(r.get("count")) for r in dyn[p]}
    tag = " (якорь)" if p == ds.get("anchor") else f" (кл. {D['cluster'][p][:2].strip('.')})"
    if p in EXTRA_DYN:
        tag = f" (доп., {EXTRA_DYN[p]['kind']}, кл. {D['cluster'][p][:2].strip('.')})"
    cells = []
    for i, m in enumerate(months):
        v = by.get(m)
        prev = by.get(months[i - 1]) if i else None
        # API отдаёт месяц без count и без share. Ноль после сотен показов — дыра в данных.
        # Октябрь 2026: у части фраз эндпоинт динамики пуст с недели 05.10 (проверено по неделям),
        # поэтому последний месяц с нулём после ненулевого — тоже дыра, а не спад.
        if v == 0 and prev and (prev >= 100 or m == months[-1]):
            v = "0 ⚠"
            gaps.append(f"{p}, {m}: API вернул пустой месяц (предыдущий {prev})")
        cells.append(v)
    t2.append([p + tag, *cells])
hdr2 = ["фраза", *months]

# ── Таблица 3 ──────────────────────────────────────────────────────────────────────────────
# Сверх двух самых частотных фраз кластера (если верхние — шум, а ядро ниже). Заполняется по выдаче.
EXTRA_T3: dict[str, list[str]] = json.loads((HERE / "extra_t3.json").read_text()) \
    if (HERE / "extra_t3.json").exists() else {}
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
for group, q, note in (json.loads((HERE / "new_phrases.json").read_text()) if (HERE / "new_phrases.json").exists() else []):
    if q not in seen:
        raise SystemExit(f"нет в выдаче: {q}")
    c, src = seen[q]
    new_rows.append([group, q, c, src, note])


# Пометки по данным этого прогона — ручные, в notes.json.
NOTES: list[str] = [f"- {x}" for x in json.loads((HERE / "notes.json").read_text())] \
    if (HERE / "notes.json").exists() else []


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



parts = [
    "# Вордстат: позиционирование фотокниги — пары, год, друзья, фото в телефоне, переезд",
    "",
    f"Снято {D['pulled_at']}, Wordstat API (Yandex Search API). Частотность — запросы за последние 30 дней.",
    "",
    "## Таблица 1. Все фразы",
    "",
    md(hdr1, [[*r[:6], r[6], r[7], r[8]] for r in t1]),
    "",
    "## Таблица 2. Динамика по месяцам, вся Россия, базовая частотность (12 самых частотных + «фотокнига» якорем + 10 доп.)",
    "",
    md(hdr2, t2, 1),
    "",
    "## Таблица 3. Расширения (две самые частотные фразы каждого кластера, топ-20)",
    "",
    md(hdr3, t3, 3),
    "",
    "## Формулировки не из списка, но по теме кластеров",
    "",
    md(["группа", "запрос", "частотность", "пришёл из фразы", "пометка"], new_rows, 2),
    "",
    "## Как снято и что было недоступно",
    "",
    f"- Дата снятия: {D['pulled_at']}. Источник — Wordstat API (Yandex Search API), не веб-интерфейс; "
    "цифры могут немного расходиться с wordstat.yandex.ru.",
    "- Таблицы 1 и 3 — число запросов за последние 30 дней. Таблица 2 — полные месяцы "
    f"{months[0]} … {months[-1]} (24 месяца); ноябрь 2026 не закончился и не взят.",
    "- Точная частотность — фраза в кавычках со «!» перед каждым словом, включая предлоги и числа "
    "(\"!фотокнига !на !14 !февраля\").",
    "- Регионы: Москва и Московская область (id 1), Санкт-Петербург и Ленинградская область (id 10174).",
    "- Доля мобильных = (телефоны + планшеты) / все устройства, по России, для всех фраз; "
    "у фраз с единицами показов доля ничего не значит.",
    *NOTES,
    *[f"- Динамика: {g}." for g in gaps],
    "",
]
(HERE / "tables.md").write_text("\n".join(parts))
print("t1", len(t1), "t2", len(t2), "x", len(months), "мес", "t3", len(t3), "new", len(new_rows))
