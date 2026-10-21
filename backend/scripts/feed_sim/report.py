"""HTML-отчёт по прогону симуляции: ответы на два вопроса владельца, кривые, разбор по
архетипам и по каждой персоне. Страница самодостаточная: графики — SVG, собранный здесь же.
"""

from __future__ import annotations

import html
import json
import statistics as st
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

NOISE = {"шум"}
ARCH_ORDER = (
    "узкий вкус",
    "цвет",
    "стиль",
    "цена",
    "магазин",
    "размер",
    "всё, кроме X",
    "всеядная",
    "придирчивая",
    "дрейф",
    "детская",
    "шум",
)
AXIS_RU = {
    "group": "группа",
    "atom": "категория",
    "store": "магазин",
    "price_band": "ценовая полоса",
    "color1": "цвет",
    "print": "принт",
    "style": "стиль",
    "silhouette": "силуэт",
    "kid_gender": "пол ребёнка",
    "kid_size": "рост / размер",
}
# Какая ось главная для архетипа — по ней видно, понят ли именно её вкус.
ARCH_AXIS = {
    "узкий вкус": "atom",
    "цвет": "color1",
    "стиль": "style",
    "цена": "price_band",
    "магазин": "store",
    "размер": "atom",
    "всё, кроме X": "color1",
    "придирчивая": "atom",
    "дрейф": "atom",
    "детская": "kid_gender",
}


def _mean(xs: Iterable[float | None]) -> float | None:
    v = [x for x in xs if x is not None]
    return sum(v) / len(v) if v else None


def _median(xs: Iterable[float | None]) -> float | None:
    v = [x for x in xs if x is not None]
    return st.median(v) if v else None


def _q(xs: Iterable[float | None], q: float) -> float | None:
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def _pct(x: float | None, digits: int = 0) -> str:
    if x is None:
        return "—"
    v = round(x * 100, digits) + 0.0  # −0,0 → 0
    return f"{v:.{digits}f}\u00a0%".replace(".", ",").replace("-", "−")


def _seeds(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        tail = "сид"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        tail = "сида"
    else:
        tail = "сидов"
    return f"{n}\u00a0{tail}"


def _num(x: float | None, digits: int = 2) -> str:
    return "—" if x is None else f"{x:.{digits}f}".replace(".", ",").replace("-", "−")


def _esc(s: Any) -> str:
    return html.escape(str(s))


# ── Сведение сидов ─────────────────────────────────────────────────────────────────────────


def load_runs(run_dir: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(run_dir.glob("seed*.json"))]


def per_persona(runs: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Персона → метрики, усреднённые по сидам (и список по сидам для разброса)."""
    acc: dict[str, dict[str, Any]] = {}
    for r in runs:
        for p in r["personas"]:
            a = acc.setdefault(
                p["id"],
                {
                    "meta": {
                        k: p[k]
                        for k in (
                            "id",
                            "name",
                            "about",
                            "archetype",
                            "position",
                            "city",
                            "like_rate",
                            "drift_from",
                            "pool",
                            "loves",
                            "sizes",
                            "budget",
                        )
                    },
                    "seeds": [],
                },
            )
            a["seeds"].append(p)
    out: dict[str, dict[str, Any]] = {}
    for pid, a in acc.items():
        seeds = [s for s in a["seeds"] if s["sessions"] and s["understanding"]]
        if not seeds:
            continue
        n_sess = max(len(s["sessions"]) for s in seeds)
        sess = []
        for i in range(n_sess):
            rows = [s["sessions"][i] for s in seeds if i < len(s["sessions"])]
            sess.append(
                {
                    k: _mean(r[k] for r in rows)
                    for k in (
                        "cards",
                        "hearts",
                        "outs",
                        "shown_u",
                        "ranked_u",
                        "base_u",
                        "oracle_u",
                        "random_u",
                        "gap_closed",
                        "stores",
                    )
                }
                | {"gap_seeds": [r["gap_closed"] for r in rows]}
            )
        n_days = max(len(s["understanding"]) for s in seeds)
        und = []
        for i in range(n_days):
            rows = [s["understanding"][i] for s in seeds if i < len(s["understanding"])]
            und.append(
                {
                    k: _mean(r.get(k) for r in rows)
                    for k in (
                        "auc",
                        "spearman",
                        "auc_live",
                        "spearman_live",
                        "belief_sd",
                        "decisions",
                        "trust",
                    )
                }
            )
        axes: dict[str, dict[str, Any]] = {}
        for s in seeds:
            for ax, v in s["understanding"][-1]["axes"].items():
                d = axes.setdefault(
                    ax, {"rho": [], "hits": [], "top": v["top_true"], "worst": v["worst_true"]}
                )
                d["rho"].append(v["spearman"])
                d["hits"].append(v["top_hits"])
        out[pid] = {
            **a["meta"],
            "sessions": sess,
            "understanding": und,
            "axes": {
                k: {
                    "rho": _mean(v["rho"]),
                    "hits": _mean(v["hits"]),
                    "top": v["top"],
                    "worst": v["worst"],
                }
                for k, v in axes.items()
            },
            "loves_shown": _mean(s["loves_shown"] for s in seeds),
            "shop_profile": seeds[0]["shop_profile"],
            "n_seeds": len(seeds),
        }
    return out


# ── SVG ───────────────────────────────────────────────────────────────────────────────────


def line_chart(
    series: Sequence[tuple[str, str, Sequence[float | None], bool]],
    *,
    labels: Sequence[str],
    ymax: float,
    height: int = 220,
    fmt_y: str = "pct",
    aria: str,
) -> str:
    """Линии по сессиям. series: (подпись, css-цвет, значения, пунктир)."""
    w, h = 640, height
    left, right, top, bottom = 44, 150, 14, 30
    iw, ih = w - left - right, h - top - bottom
    n = len(labels)

    def x(i: int) -> float:
        return left + (iw * i / (n - 1) if n > 1 else iw / 2)

    def y(v: float) -> float:
        return top + ih * (1 - min(v, ymax) / ymax)

    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{_esc(aria)}" class="chart">']
    for k in range(5):
        v = ymax * k / 4
        yy = y(v)
        lab = _pct(v) if fmt_y == "pct" else _num(v, 2)
        parts.append(
            f'<line x1="{left}" x2="{w - right}" y1="{yy:.1f}" y2="{yy:.1f}" class="grid"/>'
        )
        parts.append(
            f'<text x="{left - 6}" y="{yy + 4:.1f}" text-anchor="end" class="tick">{lab}</text>'
        )
    for i, lab in enumerate(labels):
        parts.append(
            f'<text x="{x(i):.1f}" y="{h - 8}" text-anchor="middle" class="tick">{_esc(lab)}</text>'
        )
    ends: list[tuple[float, str, str]] = []
    for name, color, vals, dashed in series:
        pts = [(x(i), y(v)) for i, v in enumerate(vals) if v is not None]
        if not pts:
            continue
        d = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        parts.append(
            f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="2.25"{dash} stroke-linejoin="round"/>'
        )
        for px, py in pts:
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="{color}"/>')
        ends.append((pts[-1][1], name, color))
    # Подписи у концов линий, разнесённые по вертикали, чтобы не слипались.
    ends.sort()
    last = -1e9
    for yy, name, color in ends:
        yy = max(yy, last + 14)
        last = yy
        parts.append(
            f'<text x="{w - right + 8}" y="{yy + 4:.1f}" class="lab" fill="{color}">{_esc(name)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def spark(vals: Sequence[float | None], *, lo: float = -0.2, hi: float = 1.0) -> str:
    w, h = 90, 22
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(pts) < 2:
        return '<span class="muted">—</span>'
    n = len(vals)

    def xy(i: int, v: float) -> tuple[float, float]:
        return 2 + (w - 4) * i / (n - 1), 2 + (h - 4) * (1 - (min(max(v, lo), hi) - lo) / (hi - lo))

    d = " ".join(f"{a:.1f},{b:.1f}" for a, b in (xy(i, v) for i, v in pts))
    zx0, zy = xy(0, 0.0)
    ex, ey = xy(*pts[-1])
    return (
        f'<svg viewBox="0 0 {w} {h}" class="spark" aria-hidden="true">'
        f'<line x1="2" x2="{w - 2}" y1="{zy:.1f}" y2="{zy:.1f}" class="grid"/>'
        f'<polyline points="{d}" fill="none" stroke="var(--primary)" stroke-width="1.6"/>'
        f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.4" fill="var(--primary)"/></svg>'
    )


# ── Страница ──────────────────────────────────────────────────────────────────────────────

CSS = """
:root{--bg:#f4ebef;--surface:#fdf7f9;--sunk:#ece0e5;--ink:#272128;--muted:#6b5e64;--line:#e6d6dc;
--primary:#a84563;--ok:#2f5e4e;--ok-tint:#e3e9e3;--warn:#944f1c;--warn-tint:#f7e4d2;--bad:#b23a48;
--bad-tint:#f5dee1;--viz-1:#5a4d9e;--viz-2:#d2718e;--viz-3:#a8552e;--viz-4:#6b5e64;
--font-display:'Unbounded','Golos Text',system-ui,sans-serif;
--font-body:'Golos Text',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#1b1619;--surface:#241e22;
--sunk:#2e262b;--ink:#f1e8ec;--muted:#b3a3aa;--line:#3b3137;--primary:#e0869f;--ok:#8fc2a8;
--ok-tint:#223029;--warn:#e3a36e;--warn-tint:#3a2a1d;--bad:#ef8a95;--bad-tint:#3a2226;
--viz-1:#a99cf0;--viz-2:#e98fab;--viz-3:#e39a70;--viz-4:#b3a3aa}}
:root[data-theme="dark"]{--bg:#1b1619;--surface:#241e22;--sunk:#2e262b;--ink:#f1e8ec;--muted:#b3a3aa;
--line:#3b3137;--primary:#e0869f;--ok:#8fc2a8;--ok-tint:#223029;--warn:#e3a36e;--warn-tint:#3a2a1d;
--bad:#ef8a95;--bad-tint:#3a2226;--viz-1:#a99cf0;--viz-2:#e98fab;--viz-3:#e39a70;--viz-4:#b3a3aa}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 var(--font-body)}
main{max-width:1040px;margin:0 auto;padding:32px 16px 64px;display:grid;grid-template-columns:minmax(0,1fr);gap:28px}
main>*{min-width:0}
h1{font:600 26px/1.2 var(--font-display);margin:0;text-wrap:balance;letter-spacing:-.01em}
h2{font:600 17px/1.3 var(--font-display);margin:0 0 12px;text-wrap:balance}
p{margin:0 0 10px;max-width:72ch}
.muted{color:var(--muted)}
.meta{display:flex;flex-wrap:wrap;gap:6px 18px;color:var(--muted);font-size:13px;margin-top:8px}
section{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:20px}
.answers{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}
.answer{border-radius:12px;padding:18px;background:var(--surface);border:1px solid var(--line)}
.answer .q{font-size:13px;color:var(--muted);margin-bottom:6px}
.answer .big{font:600 30px/1.1 var(--font-display);font-variant-numeric:tabular-nums;margin:4px 0 8px}
.answer .big small{font:500 14px var(--font-body);color:var(--muted)}
.verdict{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600}
.v-ok{background:var(--ok-tint);color:var(--ok)}.v-warn{background:var(--warn-tint);color:var(--warn)}
.v-bad{background:var(--bad-tint);color:var(--bad)}
.chart{width:100%;height:auto;display:block}
.chart .grid,.spark .grid{stroke:var(--line);stroke-width:1}
.chart .tick{fill:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}
.chart .lab{font-size:12px;font-weight:600}
.spark{width:90px;height:22px;vertical-align:middle}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}
th{text-align:left;font-weight:600;color:var(--muted);border-bottom:1px solid var(--line);padding:6px 8px;white-space:nowrap}
td{border-bottom:1px solid var(--line);padding:6px 8px;vertical-align:top}
td.n{text-align:right;white-space:nowrap}
td.who{min-width:220px}
tr:last-child td{border-bottom:0}
.chip{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;margin:2px;font-size:12px;background:var(--bg)}
.quad{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.cell{border-radius:10px;padding:12px;background:var(--bg);border:1px solid var(--line)}
.cell h3{font-size:13px;margin:0 0 6px}
details{border-top:1px solid var(--line);padding:8px 0}
summary{cursor:pointer;font-weight:600}
summary:focus-visible{outline:2px solid var(--primary);outline-offset:2px}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;color:var(--muted);margin-top:6px}
.find{margin:0;padding-left:18px}.find li{margin:0 0 8px;max-width:80ch}
@media (max-width:560px){.quad{grid-template-columns:1fr}h1{font-size:22px}}
"""


def _verdict(x: float | None, good: float, ok: float) -> str:
    if x is None:
        return ""
    x = round(x, 2)  # плашка обязана совпадать с округлённым числом на странице
    if x >= good:
        return '<span class="verdict v-ok">работает</span>'
    if x >= ok:
        return '<span class="verdict v-warn">слабо</span>'
    return '<span class="verdict v-bad">не работает</span>'


def headline(per: dict[str, dict[str, Any]]) -> dict[str, float | None]:
    real = [p for p in per.values() if p["archetype"] not in NOISE]
    return {
        "gap_first": _median(p["sessions"][0]["gap_closed"] for p in real),
        "gap_last": _median(p["sessions"][-1]["gap_closed"] for p in real),
        "shown_last": _mean(p["sessions"][-1]["shown_u"] for p in real),
        "base_last": _mean(p["sessions"][-1]["base_u"] for p in real),
        "auc_first": _median(p["understanding"][0]["auc"] for p in real),
        "auc_last": _median(p["understanding"][-1]["auc"] for p in real),
        "cards_last": _mean(p["sessions"][-1]["cards"] for p in real),
    }


def three_numbers(run: dict[str, Any]) -> dict[str, float | None]:
    """Три числа владельца (28.09) по одному сиду, «сколько из 10», персоны со вкусом:
    - «отдаёт» — нравится из показанного в последний день;
    - «понимает» — нравится из 10 лучших по вере самой ленты на конец последнего дня;
    - «учится» — то же после первой сессии (≈40 карточек): чем выше, тем быстрее учёба."""
    real = [p for p in run["personas"] if p["archetype"] not in NOISE and p["sessions"]]
    last = [p["understanding"][-1].get("belief_top10_u") for p in real]
    first = [p["understanding"][0].get("belief_top10_u") for p in real]
    start = [(p.get("understanding0") or {}).get("belief_top10_u") for p in real]
    # Мудборд действует только на взрослую ленту и сильнее всего — до её решений (волна 3).
    adult = [p for p in real if p["position"] == "main"]
    return {
        "day1": tens(_mean(p["sessions"][0]["shown_u"] for p in adult)),
        "serves_main": tens(_mean(p["sessions"][-1]["shown_u"] for p in adult)),
        "serves": tens(_mean(p["sessions"][-1]["shown_u"] for p in real)),
        "knows": tens(_mean(last)),
        "learns": tens(_mean(first)),
        "start": tens(_mean(start)),
        "oracle10": tens(_mean(p["understanding"][-1].get("oracle_top10_u") for p in real)),
        "newbie": tens(_mean(p["sessions"][-1]["base_u"] for p in real)),
        "random": tens(_mean(p["sessions"][-1]["random_u"] for p in real)),
    }


def compare_runs(dirs: Sequence[Path]) -> str:
    """Таблица «вариант × три числа» (среднее по сидам и размах)."""
    lines = [
        f"{'вариант':34s} {'отдаёт':>13s} {'понимает':>13s} {'учится':>13s} "
        f"{'после старта':>13s} {'новичок':>8s} {'1-й день взр':>13s} {'отдаёт взр':>13s}"
    ]
    for d in dirs:
        runs = load_runs(d)
        if not runs:
            continue
        per_seed = [three_numbers(r) for r in runs]
        cells = []
        for k in ("serves", "knows", "learns", "start", "day1", "serves_main"):
            v = [x[k] for x in per_seed if x[k] is not None]
            cells.append(f"{_num(_mean(v), 2)} ({_num(min(v), 1)}–{_num(max(v), 1)})" if v else "—")
        newbie = _mean(x["newbie"] for x in per_seed)
        tag = d.name.split("-", 2)[-1]
        lines.append(
            f"{tag:34s} {cells[0]:>13s} {cells[1]:>13s} {cells[2]:>13s} {cells[3]:>13s} "
            f"{_num(newbie, 2):>8s} {cells[4]:>13s} {cells[5]:>13s}"
        )
    return "\n".join(lines)


def seed_spread(runs: Sequence[dict[str, Any]]) -> dict[str, tuple[float | None, float | None]]:
    """Разброс главных чисел между сидами: (мин, макс) медиан по сиду."""
    vals: dict[str, list[float | None]] = defaultdict(list)
    for r in runs:
        h = headline(per_persona([r]))
        for k, v in h.items():
            vals[k].append(v)
    return {
        k: (
            min((x for x in v if x is not None), default=None),
            max((x for x in v if x is not None), default=None),
        )
        for k, v in vals.items()
    }


def tens(x: float | None) -> float | None:
    """Доля → «сколько из 10 карточек»."""
    return None if x is None else x * 10


def _ratio_pill(shown: float | None, base: float | None) -> str:
    if not shown or not base:
        return ""
    k = shown / base
    cls = "v-ok" if k >= 2 else "v-warn" if k >= 1.2 else "v-bad"
    return f'<span class="verdict {cls}">в {_num(k, 1)} раза больше, чем у ленты новичка</span>'


def build(
    run_dir: Path,
    *,
    compare: Path | None = None,
    findings: Sequence[str] = (),
    levers: Sequence[tuple[str, Path]] = (),
    ceiling: float | None = None,
) -> Path:
    runs = load_runs(run_dir)
    if not runs:
        raise SystemExit(f"нет seed*.json в {run_dir}")
    per = per_persona(runs)
    manifest_path = run_dir.parents[1] / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    arm = runs[0]["arm"]
    real = [p for p in per.values() if p["archetype"] not in NOISE]
    noise = [p for p in per.values() if p["archetype"] in NOISE]
    n_sess = max(len(p["sessions"]) for p in per.values())
    sess_labels = [f"день {i + 1}" for i in range(n_sess)]

    # Пункт 1: доля разрыва, первая и последняя сессия.
    shown_last = _mean(p["sessions"][-1]["shown_u"] for p in real)
    shown_first = _mean(p["sessions"][0]["shown_u"] for p in real)
    base_last = _mean(p["sessions"][-1]["base_u"] for p in real)
    auc_last = [p["understanding"][-1]["auc"] for p in real]

    curve = [
        (
            "лента",
            "var(--primary)",
            [
                _mean(p["sessions"][i]["shown_u"] for p in real if i < len(p["sessions"]))
                for i in range(n_sess)
            ],
            False,
        ),
        (
            "оракул",
            "var(--viz-1)",
            [
                _mean(p["sessions"][i]["oracle_u"] for p in real if i < len(p["sessions"]))
                for i in range(n_sess)
            ],
            True,
        ),
        (
            "неперсональная",
            "var(--viz-3)",
            [
                _mean(p["sessions"][i]["base_u"] for p in real if i < len(p["sessions"]))
                for i in range(n_sess)
            ],
            True,
        ),
        (
            "случайная",
            "var(--viz-4)",
            [
                _mean(p["sessions"][i]["random_u"] for p in real if i < len(p["sessions"]))
                for i in range(n_sess)
            ],
            True,
        ),
    ]
    ymax = max(0.2, max((v or 0) for _n, _c, vals, _d in curve for v in vals) * 1.1)
    chart_u = line_chart(
        curve,
        labels=sess_labels,
        ymax=min(1.0, ymax),
        aria="Средняя вероятность сердца на показанных карточках по дням: лента, оракул, неперсональная и случайная выдача",
    )
    und_curve = [
        (
            "AUC, вся лента",
            "var(--primary)",
            [
                _mean(p["understanding"][i]["auc"] for p in real if i < len(p["understanding"]))
                for i in range(n_sess)
            ],
            False,
        ),
        (
            "AUC, живой профиль",
            "var(--viz-1)",
            [
                _mean(
                    p["understanding"][i]["auc_live"] for p in real if i < len(p["understanding"])
                )
                for i in range(n_sess)
            ],
            True,
        ),
        ("наугад", "var(--viz-4)", [0.5] * n_sess, True),
    ]
    chart_auc = line_chart(
        und_curve,
        labels=sess_labels,
        ymax=1.0,
        fmt_y="num",
        aria="Мягкий AUC персонального скора ленты против настоящего вкуса по дням",
    )

    # По архетипам.
    by_arch: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in per.values():
        by_arch[p["archetype"]].append(p)
    arch_rows = []
    for a in ARCH_ORDER:
        ps = by_arch.get(a, [])
        if not ps:
            continue
        axis = ARCH_AXIS.get(a)
        axis_rho = _mean(p["axes"].get(axis, {}).get("rho") for p in ps) if axis else None
        arch_rows.append(
            "<tr>"
            f"<td>{_esc(a)}</td><td class=n>{len(ps)}</td>"
            f"<td class=n>{_pct(_median(p['sessions'][0]['gap_closed'] for p in ps))}</td>"
            f"<td class=n>{_pct(_median(p['sessions'][-1]['gap_closed'] for p in ps))}</td>"
            f"<td class=n>{_pct(_mean(p['sessions'][-1]['shown_u'] for p in ps))}</td>"
            f"<td class=n>{_pct(_mean(p['sessions'][-1]['base_u'] for p in ps))}</td>"
            f"<td class=n>{_num(_median(p['understanding'][0]['auc'] for p in ps))}</td>"
            f"<td class=n>{_num(_median(p['understanding'][-1]['auc'] for p in ps))}</td>"
            f"<td>{_esc(AXIS_RU.get(axis or '', '—'))} {_num(axis_rho)}</td>"
            f"<td class=n>{_num(_mean(p['sessions'][-1]['cards'] for p in ps), 0)}</td>"
            "</tr>"
        )

    # 2×2: поняла × показала.
    quad: dict[tuple[bool, bool], list[str]] = defaultdict(list)
    for p in real:
        u_ok = (p["understanding"][-1]["auc"] or 0) >= 0.65
        s_ok = (p["sessions"][-1]["gap_closed"] or 0) >= 0.25
        quad[(u_ok, s_ok)].append(
            f'<span class="chip" title="{_esc(p["about"])}">{_esc(p["id"])} {_esc(p["name"])}</span>'
        )
    quad_html = "".join(
        f'<div class="cell"><h3>{title}</h3>{"".join(quad[key]) or "<span class=muted>никого</span>"}</div>'
        for key, title in (
            ((True, True), "Поняла и показывает"),
            ((True, False), "Поняла, но не показывает: чинить выдачу (веса, квоты, свежесть)"),
            ((False, True), "Показывает, не поняв: повезло с популярным"),
            ((False, False), "Не поняла и не показывает: чинить учёбу или сигнал"),
        )
    )

    # Оси: главная ось архетипа — медиана ρ истинного и выученного.
    axis_rows = []
    for axis, ru in AXIS_RU.items():
        vals = [p["axes"][axis]["rho"] for p in real if axis in p["axes"]]
        hits = [p["axes"][axis]["hits"] for p in real if axis in p["axes"]]
        if not vals:
            continue
        axis_rows.append(
            f"<tr><td>{_esc(ru)}</td><td class=n>{len(vals)}</td><td class=n>{_num(_median(vals))}</td>"
            f"<td class=n>{_num(_mean(hits), 1)} из 3</td></tr>"
        )

    noise_rows = "".join(
        f"<tr><td>{_esc(p['id'])} {_esc(p['name'])}</td><td class=n>{_num(p['understanding'][-1]['belief_sd'], 1)}</td></tr>"
        for p in noise
    )
    real_sd = _median(p["understanding"][-1]["belief_sd"] for p in real)

    persona_rows = []
    for p in sorted(per.values(), key=lambda x: x["id"]):
        sp = p["shop_profile"]
        b = p["budget"]
        persona_rows.append(
            "<tr>"
            f"<td class=who><b>{_esc(p['id'])}</b> {_esc(p['name'])}<br><span class=muted>{_esc(p['about'])}</span></td>"
            f"<td>{_esc(p['archetype'])}</td>"
            f"<td class=n>{p['pool']:,}".replace(",", " ")
            + f"<br><span class=muted>{p['loves']} любимых</span></td>"
            f"<td>{spark([s['gap_closed'] for s in p['sessions']])}<br><span class=muted>{_pct(p['sessions'][0]['gap_closed'])} → {_pct(p['sessions'][-1]['gap_closed'])}</span></td>"
            f"<td>{spark([u['auc'] for u in p['understanding']], lo=0.3, hi=1.0)}<br><span class=muted>{_num(p['understanding'][0]['auc'])} → {_num(p['understanding'][-1]['auc'])}</span></td>"
            f"<td class=n>{'/'.join(_num(s['cards'], 0) for s in p['sessions'])}</td>"
            f"<td class=n>{_num(p['loves_shown'], 0)}</td>"
            f"<td>{_esc(b[0] or 0)}–{_esc(b[1] or '∞')} ₽<br><span class=muted>лента: {_esc(sp['price_lo'] or '—')}–{_esc(sp['price_hi'] or '—')}</span></td>"
            f"<td>{_esc(', '.join(p['sizes']) or '—')}<br><span class=muted>лента: {_esc('; '.join(','.join(v) for v in sp['sizes'].values()) or '—')}</span></td>"
            "</tr>"
        )

    # Прод-выгрузка идёт с прод-флагами (`--preset prod`); дев-каталог гоняется с флагами дев-бэка.
    # Прогоны до 28.09 вечера пресет не писали — тогда по флагам выгрузки рядом с манифестом.
    preset = runs[0].get("preset")
    if preset is None:
        archive_settings = run_dir.parents[1] / "settings.json"
        signals = archive_settings.exists() and bool(
            json.loads(archive_settings.read_text()).get("feed_signals_enabled")
        )
        preset = "prod" if signals else "dev"
    src = "прод" if preset == "prod" else "дев"
    rows = manifest.get("tables", {})
    # Сколько товаров было в ленте прогона (подмножество каталога — меньше, чем в выгрузке).
    seen = runs[0].get("catalog")
    catalog_line = (
        f"в ленте {seen.get('main', 0):,} взрослых и {seen.get('kids', 0):,} детских товаров".replace(
            ",", "\u00a0"
        )
        if seen
        else f"{rows.get('shop_products', {}).get('rows', '—')} товаров, "
        f"{rows.get('shop_stores', {}).get('rows', '—')} магазинов"
    )
    find_html = "".join(f"<li>{f}</li>" for f in findings)
    spread = seed_spread(runs) if len(runs) > 1 else {}

    def rng(key: str, fmt: Any) -> str:
        lo, hi = spread.get(key, (None, None))
        return f" (по сидам {fmt(lo)}…{fmt(hi)})" if lo is not None and hi is not None else ""

    per_seed3 = [three_numbers(r) for r in runs]
    three = {
        k: _mean(x[k] for x in per_seed3)
        for k in ("serves", "knows", "learns", "newbie", "random", "oracle10")
    }

    def spread3(key: str) -> str:
        v = [x[key] for x in per_seed3 if x[key] is not None]
        if len(v) < 2:
            return ""
        return f" (по сидам {_num(min(v), 1)}…{_num(max(v), 1)})"

    learn_curve = [
        tens(
            _mean(
                p["understanding"][d].get("belief_top10_u")
                for r in runs
                for p in r["personas"]
                if p["archetype"] not in NOISE and len(p["understanding"]) > d
            )
        )
        for d in range(n_sess)
    ]
    ceiling_line = (
        f"Если бы лента знала вкус идеально, но только по своим признакам товара, было бы "
        f"около {_num(ceiling, 1)}; «читает мысли» — {_num(three['oracle10'], 1)}. "
        if ceiling is not None
        else ""
    )
    levers_html = ""
    if levers:
        lever_rows = []
        for label, d in levers:
            lr = load_runs(d)
            if not lr:
                continue
            ps = [three_numbers(x) for x in lr]
            lever_rows.append(
                f"<tr><td>{_esc(label)}</td>"
                + "".join(
                    f"<td class=n>{_num(_mean(x[k] for x in ps), 2)}</td>"
                    for k in ("serves", "knows", "learns")
                )
                + "</tr>"
            )
        levers_html = (
            "<section><h2>Что двигает три числа</h2>"
            "<p class=muted>Тот же каталог и те же 50 человек, по 3 сида; меняется одно — "
            "то, что в строке. Сколько из 10 ей нравится.</p>"
            "<div class=scroll><table><tr><th>вариант</th><th>отдаёт</th><th>понимает</th>"
            f"<th>учится</th></tr>{''.join(lever_rows)}</table></div></section>"
        )
    compare_html = ""
    if compare is not None:
        other_runs = load_runs(compare)
        if other_runs:
            mine, other = headline(per), headline(per_persona(other_runs))
            other_arm = other_runs[0]["arm"]
            rows_c = "".join(
                f"<tr><td>{label}</td><td class=n>{fmt(mine[k])}</td><td class=n>{fmt(other[k])}</td></tr>"
                for k, label, fmt in (
                    ("gap_first", "разрыв закрыт, день 1", _pct),
                    ("gap_last", f"разрыв закрыт, день {n_sess}", _pct),
                    ("shown_last", f"доля сердец, день {n_sess}", lambda x: _pct(x, 1)),
                    ("auc_first", "AUC, день 1", _num),
                    ("auc_last", f"AUC, день {n_sess}", _num),
                    ("cards_last", f"карточек за сессию, день {n_sess}", lambda x: _num(x, 0)),
                )
            )
            compare_html = (
                f"<section><h2>Плечо {_esc(arm)} против {_esc(other_arm)}</h2>"
                "<p class=muted>v2 — живой профиль (учится на каждой странице), v1 — формула до него: "
                "вкус по категории и магазину из ночного пересчёта.</p>"
                f"<div class=scroll><table><tr><th></th><th>{_esc(arm)}</th><th>{_esc(other_arm)}</th></tr>"
                f"{rows_c}</table></div></section>"
            )
    page = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Симуляция ленты Shop</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600&family=Unbounded:wght@600&display=swap">
<style>{CSS}</style></head><body><main>
<header><h1>Лента Shop на 50 синтетических людях</h1>
<div class="meta"><span>Каталог: {_esc(src)}, выгрузка {_esc(manifest.get("exported_at", "—")[:16].replace("T", " "))}</span>
<span>{catalog_line}</span>
<span>Плечо {_esc(arm)}</span><span>{_seeds(len(runs))}, {len(per)} персон, {n_sess} дней</span></div></header>

<div class="answers">
<div class="answer"><div class="q">Отдаёт: сколько из показанного ей нравится</div>
<div class="big">{_num(three["serves"], 1)} из 10 <small>карточек на {n_sess}-й день{spread3("serves")}</small></div>
<p>Лента новичка без персонализации даёт {_num(three["newbie"], 1)}, случайная {_num(three["random"], 1)}. В первый день наша лента даёт {_num(tens(shown_first), 1)}.</p>
{_ratio_pill(shown_last, base_last)}</div>
<div class="answer"><div class="q">Понимает: из 10 лучших вещей по её мнению нравится</div>
<div class="big">{_num(three["knows"], 1)} из 10 <small>на конец {n_sess}-го дня{spread3("knows")}</small></div>
<p>Десятка, которую лента сама считает лучшей для человека (среди ещё не показанного). {ceiling_line}AUC по всему каталогу {_num(_median(auc_last))}: в {_num((_median(auc_last) or 0) * 100, 0)} парах «нравится / нет» из 100 лента ставит первую выше.</p></div>
<div class="answer"><div class="q">Учится: как растёт понимание</div>
<div class="big">{_num(three["learns"], 1)} из 10 <small>после первой сессии{spread3("learns")}</small></div>
<p>По дням: {" → ".join(_num(v, 1) for v in learn_curve)}. Первая сессия — около 40 карточек, дальше по 40 в день.</p></div>
</div>
{levers_html}
{compare_html}

{"<section><h2>Что видно</h2><ol class=find>" + find_html + "</ol></section>" if find_html else ""}

<section><h2>Что показывала лента</h2>
<p class="muted">Средняя вероятность сердца на показанных карточках, по персонам со вкусом. Оракул — лучшие вещи её каталога, которых она ещё не видела; неперсональная — лента человека без истории с теми же городом и фильтрами.</p>
{chart_u}</section>

<section><h2>Что поняла лента</h2>
<p class="muted">Персональный скор ленты по каждому товару против настоящего вкуса. «Вся лента» — живой профиль плюс профиль Shop (размер, коридор цены), без свежести и квот; «живой профиль» — только то, что выучено из сердец, скипов и внимания.</p>
{chart_auc}</section>

<section><h2>По архетипам</h2><div class="scroll"><table>
<tr><th>архетип</th><th>n</th><th>разрыв, день 1</th><th>разрыв, день {n_sess}</th><th>сердца, лента</th><th>сердца, неперс.</th><th>AUC, день 1</th><th>AUC, день {n_sess}</th><th>главная ось, ρ</th><th>карточек в последний день</th></tr>
{"".join(arch_rows)}</table></div>
<p class="muted">Разрыв: (лента − неперсональная) / (оракул − неперсональная). ρ главной оси — согласие выученного вклада значений (цвета, магазина…) с тем, как на самом деле распределён её вкус.</p></section>

<section><h2>Поняла и показала</h2>
<p class="muted">Порог «поняла» — AUC ≥ 0,65 на последний день, «показала» — закрыто ≥ 25 % разрыва.</p>
<div class="quad">{quad_html}</div></section>

<section><h2>Какие оси учатся</h2><div class="scroll"><table>
<tr><th>ось</th><th>персон</th><th>ρ истинного и выученного</th><th>совпадение топ-3</th></tr>{"".join(axis_rows)}</table></div>
<p class="muted">Медиана по персонам, у которых на оси ≥ 2 значений с 15+ товарами. Отрицательная ρ — лента выучила обратное.</p></section>

<section><h2>Проверка на шум</h2>
<p>У персон без вкуса (свайпают наугад) лента не должна строить уверенный профиль. Разброс персонального скора по каталогу:</p>
<div class="scroll"><table><tr><th>персона</th><th>разброс скора</th></tr>{noise_rows}
<tr><td class=muted>медиана персон со вкусом</td><td class=n>{_num(real_sd, 1)}</td></tr></table></div></section>

<section><h2>Каждая персона</h2><div class="scroll"><table>
<tr><th>персона</th><th>архетип</th><th>каталог</th><th>разрыв по дням</th><th>AUC по дням</th><th>карточек</th><th>любимых показано</th><th>бюджет</th><th>размеры</th></tr>
{"".join(persona_rows)}</table></div></section>

<section><h2>Как это устроено</h2>
<p>Персона — скрытый вкус (веса по категории, цвету, стилю, принту, силуэту, магазину, цене и размеру плюс то, чего лента не видит: бренд внутри магазина, ткань и детали из названия) и личный шум на каждую вещь. Из вкуса считается вероятность сердца по каждому товару её ленты; сдвиг подобран под её долю сердец. Поведение — через настоящие ручки ленты: сердце, скип с временем на карточке, листанием фото, зумом и вторым экраном, уход в магазин; фильтры у тех, кто ими пользуется. Пять сессий по дню, ночью настоящий пересчёт. Сессия кончается, когда просмотрено 40 карточек или 20 подряд без сердца.</p>
<p class="muted">Чего это не скажет: есть ли у живых людей такие вкусы и так ли они себя ведут. Симуляция проверяет механику: если вкус такой, поймает ли его лента.</p></section>
</main></body></html>"""
    out = run_dir / "report.html"
    out.write_text(page)
    return out
