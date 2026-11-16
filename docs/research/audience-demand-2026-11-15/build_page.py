"""Собирает audience.html из raw/wordstat.json и raw/dfs_*.json. Запуск: python3 build_page.py"""

import html
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
W = json.loads((HERE / "raw" / "wordstat.json").read_text())
V = json.loads((HERE / "raw" / "dfs_volume.json").read_text())
D = json.loads((HERE / "raw" / "dfs_demography.json").read_text())


def tot(ph: str) -> int:
    return int(W["top"][ph]["totalCount"])


def avg12(ph: str) -> int:
    c = [int(r["count"]) for r in W["dynamics"][ph]]
    return round(sum(c[-12:]) / 12)


def yoy(ph: str) -> float:
    c = [int(r["count"]) for r in W["dynamics"][ph]]
    h = len(c) - 12
    return (sum(c[-12:]) / 12) / (sum(c[:h]) / h) - 1


def tail(ph: str, needle: str) -> int:
    for r in W["top"][ph]["results"]:
        if r["phrase"] == needle:
            return int(r["count"])
    raise KeyError(needle)


def fmt(n: float) -> str:
    return f"{n:,.0f}".replace(",", " ")


def k(n: float) -> str:
    return f"{n / 1000:.0f} тыс" if n >= 10000 else (f"{n / 1000:.1f} тыс".replace(".", ",") if n >= 1000 else fmt(n))


weather = sum(tail("что надеть", p) for p in [
    "что надеть в 2", "что надеть в 3", "что надеть в 5", "что надеть в 1", "что надеть в 4",
    "что надеть в 10", "погода что надеть", "что надеть сегодня", "что надеть на улицу", "что надеть осенью",
])

JOBS = [
    ("С чем носить вещь", avg12("с чем носить"), "«с чем носить»: юбку, брюки, коричневый, джинсы, пальто",
     "Нить, образы из Шкафа, лента магазинов", "сильное", "Главный спрос. В приложении спрятан: Нить не на первом экране, 5 ответов бесплатно"),
    ("Кто я по стилю", avg12("цветотип") + avg12("тип фигуры") + tot("кибби"), "«цветотип», «тип фигуры», «кибби», тесты по фото",
     "Коллаж мудборда, «Что учитываю»", "слабое", "Цветотипа и типа фигуры в продукте нет. Это вход и повод поделиться, не удержание"),
    ("Что надеть сегодня", avg12("что надеть"), "«что надеть»: по погоде, в +3, сегодня, на свадьбу, ребёнку",
     "«Сегодня»: образ под погоду на её фото", "сильное", f"Не меньше {k(weather)} запросов в месяц прямо про погоду и «сегодня»"),
    ("Что сейчас модно", avg12("что модно") + tot("модные тренды") + tot("модные образы"), "«что модно осенью», «модные тренды», «модные образы»",
     "Лента магазинов, автопостинг", "среднее", "Читают статьи и подборки. В приложении ответа «что модно» в явном виде нет"),
    ("Подобрать образ, стилист по одежде", avg12("подобрать образ") + tail("стилист", "стилист одежды") + tot("подбор одежды") + avg12("ии стилист") + avg12("стилист онлайн"),
     "«подобрать образ по фото», «ии стилист», «стилист одежды»", "Нить", "сильное", "Растёт быстрее всех: «ии стилист» вырос за год в 5,7 раза"),
    ("Собрать гардероб системно", avg12("капсульный гардероб") + avg12("базовый гардероб") + tot("капсула одежды") + avg12("разбор гардероба"),
     "«капсульный гардероб», «базовый гардероб», «разбор гардероба»", "Шкаф, образы из своих вещей", "среднее", "Небольшая, но самая платёжеспособная группа: это клиенты живых стилистов"),
    ("Примерить до покупки", tot("примерка ламода") + tot("примерка вайлдберриз") + tail("примерка онлайн", "примерка одежды онлайн") + tot("примерить одежду по фото") + avg12("виртуальная примерочная") + tot("примерка одежды нейросеть"),
     "«примерка ламода», «примерка вайлдберриз», «примерить одежду по фото»", "Примерка на своём фото", "сильное", "Ищут примерку внутри маркетплейса, а не отдельное приложение. Это функция, не причина прийти"),
    ("Приложение для гардероба", tot("гардероб приложение") + tot("приложение для подбора одежды") + tot("приложение стилист"),
     "«приложение для гардероба», «приложение стилист»", "Весь продукт", "сильное", "Так мы называем себя в сторах и на лендинге. Так почти никто не ищет"),
    ("Стиль по знаку зодиака", tot("стиль по знаку зодиака") + tot("одежда по знаку зодиака"), "«одежда по знаку зодиака»",
     "Карта знака, образ по знаку", "сильное", "Поискового спроса нет. Работает только как контент в ленте и канале"),
]
MAXJ = max(j[1] for j in JOBS)


def bars() -> str:
    rows = []
    for name, val, ex, *_ in sorted(JOBS, key=lambda j: -j[1]):
        w = max(val / MAXJ * 100, 0.4)
        rows.append(
            f'<div class="bar"><div class="bar__name">{name}<span>{html.escape(ex)}</span></div>'
            f'<div class="bar__track"><i style="width:{w:.2f}%"></i></div><div class="bar__val">{k(val)}</div></div>'
        )
    return "\n".join(rows)


def fit_rows() -> str:
    out = []
    for name, val, _ex, where, fit, note in sorted(JOBS, key=lambda j: -j[1]):
        out.append(f'<tr><th scope="row">{name}</th><td class="num">{k(val)}</td><td>{where}</td>'
                   f'<td><span class="pill pill--{ {"сильное": "ok", "среднее": "mid", "слабое": "low"}[fit] }">{fit}</span></td><td>{note}</td></tr>')
    return "\n".join(out)


def spark(ph: str, label: str | None = None) -> str:
    rows = W["dynamics"][ph]
    c = [int(r["count"]) for r in rows]
    mx, n = max(c), len(c)
    pts = " ".join(f"{4 + i * 152 / (n - 1):.1f},{44 - v / mx * 38:.1f}" for i, v in enumerate(c))
    area = f"4,46 {pts} 156,46"
    y = yoy(ph)
    lx, ly = 4 + (n - 1) * 152 / (n - 1), 44 - c[-1] / mx * 38
    cls = "up" if y > 0.05 else ("down" if y < -0.05 else "flat")
    return (
        f'<figure class="spark"><figcaption>{label or "«" + ph + "»"}</figcaption>'
        f'<svg viewBox="0 0 160 50" role="img" aria-label="{html.escape(ph)}: динамика за два года">'
        f'<polygon class="spark__area" points="{area}"/><polyline class="spark__line" points="{pts}" fill="none"/>'
        f'<circle class="spark__dot" cx="{lx:.1f}" cy="{ly:.1f}" r="2.6"/></svg>'
        f'<div class="spark__meta"><b>{k(avg12(ph))}</b> в мес <span class="delta delta--{cls}">{y:+.0%}</span></div></figure>'
    )


def sv(loc: str, kw: str) -> int:
    return (V[loc].get(kw) or {}).get("sv") or 0


MIRROR = [
    ("что надеть", "what to wear", tot("что надеть")),
    ("цветотип", "color analysis", tot("цветотип")),
    ("тип фигуры", "body type", tot("тип фигуры")),
    ("кибби", "kibbe body type", tot("кибби")),
    ("капсульный гардероб", "capsule wardrobe", tot("капсульный гардероб")),
    ("приложение для гардероба", "wardrobe app", tot("приложение для гардероба")),
    ("ии стилист", "ai stylist", tot("ии стилист")),
    ("персональный стилист", "personal stylist", tot("персональный стилист")),
    ("виртуальная примерочная", "virtual try on", tot("виртуальная примерочная")),
    ("стиль по знаку зодиака", "zodiac style", tot("стиль по знаку зодиака")),
]


def mirror_rows() -> str:
    return "\n".join(
        f'<tr><th scope="row">{ru}</th><td class="num">{fmt(rv)}</td><td>{en}</td>'
        f'<td class="num">{fmt(sv("US", en))}</td><td class="num">{fmt(sv("WORLD", en))}</td></tr>'
        for ru, en, rv in MIRROR
    )


BRANDS = ["whering", "acloset", "indyx", "alta app", "stylebook app", "cladwell"]
CATS = ["wardrobe app", "closet app", "digital closet", "outfit planner app", "virtual closet", "digital wardrobe"]
brand_sum = sum(sv("WORLD", b) for b in BRANDS)
cat_sum = sum(sv("WORLD", c) for c in CATS)

demo: dict[str, dict] = {}
for batch in D["US"]:
    for it in (batch["result"] or [{}])[0].get("items") or []:
        dm = it.get("demography") or {}
        for sec in ("age", "gender"):
            for row in dm.get(sec) or []:
                demo.setdefault(row["keyword"], {})[sec] = {x["type"]: x["value"] for x in row["values"]}

DEMO_ORDER = [
    ("what to wear", "что надеть"), ("outfit ideas", "идеи образов"), ("color analysis", "цветотип"),
    ("kibbe body type", "кибби"), ("style quiz", "тест на стиль"), ("capsule wardrobe", "капсульный гардероб"),
    ("closet app", "приложение для шкафа"), ("personal stylist", "личный стилист"), ("ai stylist", "ИИ-стилист"),
    ("virtual try on", "виртуальная примерка"),
]
AGES = ["18-24", "25-34", "35-44", "45-54", "55-64"]


def demo_rows() -> str:
    out = []
    for en, ru in DEMO_ORDER:
        d = demo[en]
        f, m = d["gender"]["female"], d["gender"]["male"]
        share = f / (f + m)
        cells = "".join(
            f'<td class="heat" style="--v:{d["age"][a] / 100:.2f}">{d["age"][a]}</td>' for a in AGES
        )
        out.append(f'<tr><th scope="row">{ru}<span>{en}</span></th><td class="num">{share:.0%}</td>{cells}</tr>')
    return "\n".join(out)



APPS = json.loads((HERE / "raw" / "dfs_apps.json").read_text())
WB = json.loads((HERE / "raw" / "wordstat_brands.json").read_text()) if (HERE / "raw" / "wordstat_brands.json").exists() else None
WCACHE = json.loads((HERE / "raw" / "wordstat-cache.json").read_text())


def votes(store: str, kw: str) -> int | None:
    items = APPS.get(store, {}).get(kw) or []
    return (items[0].get("rating") or {}).get("votes_count") if items else None


def brand(kw: str) -> tuple[int, float | None, float | None]:
    """Поиск бренда по миру: объём, изменение за 4 года и за последний год (12 мес к предыдущим 12)."""
    r = V["WORLD"].get(kw) or {}
    m = sorted(r.get("monthly") or [])
    first, prev, last = sum(x[2] or 0 for x in m[:12]), sum(x[2] or 0 for x in m[-24:-12]), sum(x[2] or 0 for x in m[-12:])
    return r.get("sv") or 0, (last / first - 1 if first else None), (last / prev - 1 if prev else None)


def ru_brand(ph: str) -> int:
    for key, val in WCACHE.items():
        body = json.loads(key)[1]
        if body.get("phrase") == ph and "devices" not in body and "numPhrases" in body:
            return int(val.get("totalCount", 0))
    raise KeyError(ph)


RIVALS = [
    ("Alta", "США, 2025", "ИИ-стилист: шкаф, образ на день по погоде, примерка на аватаре, покупки. Бесплатна, живёт на комиссии магазинов", "alta daily ai stylist", None, "растёт", "ok", "19,5 тыс оценок в App Store за полтора года, $11 млн и ещё $20 млн в октябре 2026. Встраивается в приложения магазинов. Запрос бренда неоднозначен, не считали"),
    ("Whering", "Великобритания, 2021", "Цифровой шкаф, перебор образов, мудборды, ресейл. Бесплатна", "whering", "whering", "растёт", "ok", "Выросла в 4,7 раза за четыре года и остановилась. Почти $14 млн инвестиций, заявляет 10 млн пользователей, выручку не раскрывает"),
    ("Acloset", "Корея, 2021", "ИИ-шкаф с рекомендациями и сообществом", "acloset", "acloset", "растёт", "ok", "1 млн за 20 месяцев без рекламы, 95 % пользователей вне Кореи"),
    ("Indyx", "США, около 2021", "Шкаф с аналитикой и живые стилисты за деньги", "indyx", "indyx", "растёт", "ok", "Нишевый, но растёт: около 1 000 клиентов стилистов за первый год"),
    ("Lamoda «Гид по стилю»", "Россия, 2025", "ИИ-стилист, примерка на своём фото, «с чем носить», с 06.11.2026 гардероб из покупок. Только свой каталог", "lamoda", None, "растёт", "ok", "Больше 1 млн примеривших в апреле 2026. Оценки в сторах относятся ко всему магазину"),
    ("GetWardrobe", "русский язык, с 2013", "Шкаф, ИИ-стилист под погоду и планы, режим для стилистов", "getwardrobe", None, "малый", "mid", "Единственный локальный игрок на тех же ключах. $49,99 в год"),
    ("Style DNA", "с 2018", "Цветотип по фото, ИИ-стилист, покупки", "style dna", "style dna", "падает", "low", "Росла на платной рекламе в соцсетях, в США интерес упал на 64 % за год"),
    ("Dressika", "около 2020", "Цветотип по фото, подписка по неделям", "dressika", "dressika", "разовый интерес", "mid", "Зарабатывает на импульсе, не на привычке"),
    ("Combyne", "около 2015", "Конструктор образов и сообщество", "combyne", "combyne", "падает", "low", "Самая большая база оценок в категории, интерес уходит четвёртый год"),
    ("Stylebook", "США, 2009", "Ручной органайзер шкафа, только iPhone, $4,99 разово", "stylebook", "stylebook app", "стоит", "mid", "Старейший. Утилита для энтузиастов без роста"),
    ("Cladwell", "США, 2016", "Капсула, образ на день, ИИ-чат, цветотип", "cladwell", "cladwell", "падает", "low", "Упёрся в потолок подписки, продан при годовой выручке около $330 тыс"),
]


def rival_rows() -> str:
    out = []
    for name, where, what, kw, bkw, state, cls, note in RIVALS:
        g, a = votes("google", kw), votes("apple", kw)
        if bkw:
            sv_, ch4, ch1 = brand(bkw)
            dc = lambda c: "up" if c > 0.1 else "down" if c < -0.1 else "flat"
            b = f'{fmt(sv_)}<span class="sub">за год <b class="delta delta--{dc(ch1)}">{ch1:+.0%}</b> · за 4 года <b class="delta delta--{dc(ch4)}">{ch4:+.0%}</b></span>'
            state, cls = ("растёт", "ok") if ch1 > 0.1 else ("падает", "low") if ch1 < -0.1 else ("на плато", "mid")
        else:
            b = '<span class="sub">нет данных</span>'
        out.append(
            f'<tr><th scope="row">{name}<span>{where}</span></th><td>{what}</td>'
            f'<td class="num">{fmt(g) if g else "—"}</td><td class="num">{fmt(a) if a else "—"}</td>'
            f'<td class="num">{b}</td><td><span class="pill pill--{cls}">{state}</span></td><td>{note}</td></tr>')
    return "\n".join(out)


FEATS = ["Свой шкаф", "Образ на день по погоде", "ИИ-стилист в чате", "Примерка на своём фото", "Вещи разных магазинов", "Коллаж или типология", "По-русски"]
MATRIX = [
    ("SWAP 2.0", [2, 2, 2, 2, 2, 2, 2]),
    ("Alta", [2, 2, 2, 1, 2, 0, 0]),
    ("Lamoda", [1, 0, 2, 2, 0, 0, 2]),
    ("GetWardrobe", [2, 2, 2, 0, 0, 0, 2]),
    ("Cladwell", [2, 2, 2, 1, 0, 2, 0]),
    ("Whering", [2, 1, 0, 1, 1, 2, 0]),
    ("Acloset", [2, 1, 1, 0, 0, 0, 1]),
    ("Style DNA", [1, 0, 2, 0, 2, 2, 0]),
    ("Indyx", [2, 0, 0, 0, 0, 0, 0]),
    ("Stylebook", [2, 0, 0, 0, 0, 0, 0]),
]


def matrix_rows() -> str:
    mark = {2: '<span class="dot dot--2" title="есть"></span>', 1: '<span class="dot dot--1" title="частично"></span>', 0: '<span class="dot dot--0" title="нет"></span>'}
    return "\n".join(
        f'<tr{" class=\"us\"" if n == "SWAP 2.0" else ""}><th scope="row">{n}</th>' + "".join(f"<td>{mark[v]}</td>" for v in row) + f'<td class="num">{sum(1 for v in row if v == 2)}</td></tr>'
        for n, row in MATRIX)

school = tail("в чем пойти", "в чем пойти в школу") + tail("в чем пойти", "в чем можно пойти в школу")
men = tail("как одеться", "как одеться мужчине")
women = tail("как одеться", "как одеваются женщины") + tail("как одеться", "как одеваются девушки")

PAGE = f"""<title>Спрос и аудитория SWAP</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600&family=Unbounded:wght@500;600&display=swap">
<style>
/* Раскладка: одна колонка для чтения, графики и таблицы шире текста, без карточек вокруг разделов. */
:root {{
  --bg: oklch(98.5% 0.004 350); --surface: oklch(96% 0.008 350); --ink: oklch(22% 0.03 340);
  --muted: oklch(46% 0.03 340); --line: oklch(88% 0.012 345); --accent: oklch(50% 0.19 352);
  --accent-soft: oklch(92% 0.045 352); --ok: oklch(46% 0.11 160); --mid: oklch(52% 0.11 75); --low: oklch(50% 0.15 28);
  --display: "Unbounded", "Golos Text", system-ui, sans-serif; --body: "Golos Text", system-ui, -apple-system, "Segoe UI", sans-serif;
}}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{
  --bg: oklch(18% 0.018 340); --surface: oklch(23% 0.022 340); --ink: oklch(94% 0.01 350);
  --muted: oklch(72% 0.025 345); --line: oklch(33% 0.025 340); --accent: oklch(74% 0.15 352);
  --accent-soft: oklch(34% 0.08 352); --ok: oklch(76% 0.12 160); --mid: oklch(80% 0.11 80); --low: oklch(74% 0.13 28); color-scheme: dark }} }}
:root[data-theme="dark"] {{
  --bg: oklch(18% 0.018 340); --surface: oklch(23% 0.022 340); --ink: oklch(94% 0.01 350);
  --muted: oklch(72% 0.025 345); --line: oklch(33% 0.025 340); --accent: oklch(74% 0.15 352);
  --accent-soft: oklch(34% 0.08 352); --ok: oklch(76% 0.12 160); --mid: oklch(80% 0.11 80); --low: oklch(74% 0.13 28); color-scheme: dark }}
body {{ background: var(--bg); color: var(--ink); font: 400 16px/1.6 var(--body); }}
.wrap {{ max-width: 980px; margin: 0 auto; padding-block: 40px 72px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); display: flex; flex-direction: column; gap: 56px; }}
header p.kicker {{ color: var(--muted); font-size: 14px; margin: 0 0 14px; }}
h1 {{ font: 600 clamp(26px, 5vw, 40px)/1.15 var(--display); letter-spacing: -0.02em; margin: 0 0 20px; text-wrap: balance; }}
h2 {{ font: 600 clamp(19px, 3vw, 24px)/1.25 var(--display); letter-spacing: -0.015em; margin: 0 0 14px; text-wrap: balance; }}
h3 {{ font: 600 17px/1.3 var(--body); margin: 0 0 6px; }}
p {{ margin: 0 0 12px; max-width: 68ch; text-wrap: pretty; }}
.lead {{ font-size: 19px; line-height: 1.5; max-width: 62ch; }}
.note {{ color: var(--muted); font-size: 14px; }}
section {{ display: flex; flex-direction: column; gap: 14px; min-width: 0; }}
.answer {{ background: var(--surface); border-radius: 14px; padding: 22px 24px; display: grid; gap: 14px; }}
.answer dl {{ margin: 0; display: grid; gap: 14px; }}
.answer dt {{ font-weight: 600; color: var(--accent); font-size: 14px; }}
.answer dd {{ margin: 2px 0 0; max-width: 70ch; }}
.bars {{ display: grid; gap: 10px; }}
.bar {{ display: grid; grid-template-columns: minmax(170px, 290px) 1fr 76px; gap: 14px; align-items: center; }}
.bar__name {{ font-weight: 600; line-height: 1.25; min-width: 0; }}
.bar__name span {{ display: block; font-weight: 400; font-size: 13px; color: var(--muted); }}
.bar__track {{ height: 18px; }}
.bar__track i {{ display: block; height: 100%; background: var(--accent); border-radius: 0 4px 4px 0; min-width: 2px; }}
.bar__val {{ font-variant-numeric: tabular-nums; font-weight: 600; text-align: right; white-space: nowrap; }}
@media (max-width: 620px) {{ .bar {{ grid-template-columns: 1fr 76px; }} .bar__name {{ grid-column: 1 / -1; }} }}
.scroll {{ overflow-x: auto; }}
table {{ border-collapse: collapse; width: 100%; font-size: 14.5px; line-height: 1.4; }}
th, td {{ text-align: left; padding: 10px 12px 10px 0; border-bottom: 1px solid var(--line); vertical-align: top; }}
thead th {{ font-weight: 500; color: var(--muted); font-size: 13px; white-space: nowrap; }}
tbody th {{ font-weight: 600; min-width: 150px; }}
tbody th span {{ display: block; font-weight: 400; font-size: 12.5px; color: var(--muted); }}
.num {{ font-variant-numeric: tabular-nums; white-space: nowrap; text-align: right; padding-right: 18px; }}
thead th.num {{ text-align: right; }}
.pill {{ display: inline-block; padding: 1px 9px; border-radius: 99px; font-size: 12.5px; font-weight: 600; border: 1px solid currentColor; white-space: nowrap; }}
.pill--ok {{ color: var(--ok); }} .pill--mid {{ color: var(--mid); }} .pill--low {{ color: var(--low); }}
.heat {{ text-align: center; font-variant-numeric: tabular-nums; background: color-mix(in oklch, var(--accent) calc(var(--v) * 46%), transparent); padding: 10px 6px; min-width: 46px; }}
.segs {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 28px 32px; }}
.seg {{ border-top: 3px solid var(--accent); padding-top: 12px; min-width: 0; }}
.seg .size {{ font: 600 22px/1.2 var(--display); letter-spacing: -0.02em; margin-bottom: 8px; }}
.seg .size small {{ font: 400 13px var(--body); color: var(--muted); letter-spacing: 0; }}
.seg ul {{ margin: 8px 0 0; padding-left: 18px; font-size: 14.5px; }}
.seg li {{ margin-bottom: 4px; }}
.sparks {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 22px 28px; }}
.spark {{ margin: 0; min-width: 0; }}
.spark figcaption {{ font-weight: 600; font-size: 14.5px; margin-bottom: 4px; }}
.spark svg {{ width: 100%; height: auto; display: block; }}
.spark__area {{ fill: var(--accent-soft); }} .spark__line {{ stroke: var(--accent); stroke-width: 1.8; stroke-linejoin: round; }} .spark__dot {{ fill: var(--accent); }}
.spark__meta {{ font-size: 13.5px; color: var(--muted); font-variant-numeric: tabular-nums; }}
.spark__meta b {{ color: var(--ink); }}
.delta {{ font-weight: 600; margin-left: 4px; }} .delta--up {{ color: var(--ok); }} .delta--down {{ color: var(--low); }} .delta--flat {{ color: var(--muted); }}
.duo {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 20px 32px; }}
.big {{ font: 600 30px/1.1 var(--display); letter-spacing: -0.02em; }}
.big + p {{ margin-top: 6px; }}
ol.moves {{ margin: 0; padding-left: 22px; display: grid; gap: 12px; max-width: 72ch; }}
ol.moves li::marker {{ font-weight: 600; color: var(--accent); }}
footer {{ border-top: 1px solid var(--line); padding-top: 18px; color: var(--muted); font-size: 13.5px; }}
footer ul {{ margin: 6px 0 0; padding-left: 18px; max-width: 78ch; }}

.verdict {{ gap: 22px; }}
.ladder {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 0; align-items: end; }}
.rung {{ display: flex; flex-direction: column; gap: 8px; padding: 16px 16px 18px; border-left: 1px solid var(--line); min-width: 0; }}
.rung:first-child {{ border-left: 0; padding-left: 0; }}
.rung__step {{ font: 600 12.5px var(--body); color: var(--muted); letter-spacing: .04em; text-transform: uppercase; }}
.rung__q {{ font: 600 16px/1.25 var(--body); }}
.rung__fact {{ font: 600 clamp(20px, 2.4vw, 27px)/1.1 var(--display); letter-spacing: -0.02em; }}
.rung__note {{ font-size: 13.5px; line-height: 1.4; color: var(--muted); }}
.meter {{ display: flex; gap: 4px; align-items: center; margin-top: 2px; }}
.meter i {{ flex: 1; height: 8px; border-radius: 2px; background: var(--line); }}
.rung--3 .meter i {{ background: var(--ok); }}
.rung--1 .meter i:first-child {{ background: var(--mid); }}
.rung__state {{ font-size: 12.5px; font-weight: 600; }}
.rung--3 .rung__state {{ color: var(--ok); }} .rung--1 .rung__state {{ color: var(--mid); }} .rung--0 .rung__state {{ color: var(--low); }}
.rung--3 {{ padding-top: 64px; }} .rung--1 {{ padding-top: 34px; }}
.rung--0 .rung__fact {{ color: var(--muted); }}
@media (max-width: 860px) {{ .ladder {{ grid-template-columns: 1fr; }} .rung, .rung:first-child {{ border-left: 0; border-top: 1px solid var(--line); padding: 14px 0; }} .rung:first-child {{ border-top: 0; }} }}
.path {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)) minmax(0, 1.25fr); gap: 10px; align-items: stretch; }}
.path__step, .path__gate {{ background: var(--surface); border-radius: 10px; padding: 12px 14px; font-size: 14px; line-height: 1.4; min-width: 0; position: relative; }}
.path__step b {{ display: block; font-size: 12.5px; color: var(--accent); margin-bottom: 2px; }}
.path__step:not(:last-of-type)::after {{ content: "→"; position: absolute; right: -11px; top: 50%; translate: 0 -50%; color: var(--muted); z-index: 1; font-size: 13px; }}
.path__gate {{ background: var(--accent); color: var(--bg); font-weight: 600; }}
.path__gate small {{ display: block; font-weight: 400; font-size: 13px; opacity: .9; margin-top: 3px; }}
.outcomes {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px 18px; }}
.outcomes div {{ border-top: 3px solid var(--ok); padding-top: 8px; font-size: 14.5px; }}
.outcomes div + div {{ border-top-color: var(--low); }}
.outcomes b {{ display: block; }}
@media (max-width: 860px) {{ .path {{ grid-template-columns: 1fr; }} .path__step:not(:last-of-type)::after {{ content: "↓"; right: auto; left: 50%; top: auto; bottom: -15px; translate: -50% 0; }} }}

.waves {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 18px 28px; }}
.wave {{ border-top: 3px solid var(--line); padding-top: 10px; min-width: 0; font-size: 14.5px; }}
.wave:last-child {{ border-top-color: var(--accent); }}
.wave b {{ display: block; font-size: 16px; }}
.wave small {{ color: var(--muted); font-size: 13px; }}
.dot {{ display: inline-block; width: 13px; height: 13px; border-radius: 50%; border: 1.5px solid var(--muted); vertical-align: middle; }}
.dot--2 {{ background: var(--accent); border-color: var(--accent); }}
.dot--1 {{ background: linear-gradient(90deg, var(--accent) 50%, transparent 50%); border-color: var(--accent); }}
.matrix td {{ text-align: center; padding-right: 6px; }}
.matrix thead th {{ white-space: normal; text-align: center; min-width: 74px; line-height: 1.25; }}
.matrix thead th:first-child {{ text-align: left; }}
.matrix tr.us th, .matrix tr.us td {{ background: var(--surface); }}
.legend {{ display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 13px; color: var(--muted); }}
.sub {{ display: block; font-size: 12.5px; color: var(--muted); font-weight: 400; white-space: nowrap; }}
.sub b {{ font-weight: 600; }}
.legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
</style>
<div class="wrap">
<header>
  <p class="kicker">SWAP 2.0 · спрос в Яндексе по России и в Google по США и миру · снято 15.11.2026</p>
  <h1>Люди не ищут приложение для гардероба. Они ищут, с чем это носить</h1>
  <p class="lead">Запрос «приложение для гардероба» в Яндексе набирают {k(tot("приложение для гардероба"))} раз в месяц. «С чем носить» набирают {k(avg12("с чем носить"))} раз, «что надеть» ещё {k(avg12("что надеть"))}. SWAP отвечает на оба вопроса, но называет себя словами, которыми никто не пользуется.</p>
</header>


<section class="verdict" aria-labelledby="v-h">
  <h2 id="v-h">Стоит ли развивать: что доказано, а что нет</h2>
  <p>Данные о спросе закрывают первые две ступени. Дальше начинается то, чего поиск не показывает, и чего мы у себя ещё не мерили. Смена подачи двигает только верх этой лестницы.</p>
  <div class="ladder">
    <div class="rung rung--3"><span class="rung__step">Ступень 1</span><span class="rung__q">Проблема есть?</span>
      <span class="rung__fact">{k(avg12("с чем носить") + avg12("что надеть"))}</span>
      <span class="rung__note">запросов в месяц на «с чем носить» и «что надеть», 90 % с телефона</span>
      <span class="meter"><i></i><i></i><i></i></span><span class="rung__state">доказано</span></div>
    <div class="rung rung--3"><span class="rung__step">Ступень 2</span><span class="rung__q">Продукт в неё попадает?</span>
      <span class="rung__fact">{sum(1 for j in JOBS if j[4] == "сильное")} из {len(JOBS)}</span>
      <span class="rung__note">задач закрыты по смыслу. Спрос на машинный ответ растёт: «ии стилист» в 5,7 раза за год</span>
      <span class="meter"><i></i><i></i><i></i></span><span class="rung__state">доказано по смыслу</span></div>
    <div class="rung rung--1"><span class="rung__step">Ступень 3</span><span class="rung__q">Нужно именно приложение?</span>
      <span class="rung__fact">{k(tot("гардероб приложение") + tot("приложение для подбора одежды") + tot("приложение стилист"))}</span>
      <span class="rung__note">запросов на категорию. Те же вопросы бесплатно закрывают статьи, Алиса, ChatGPT и Lamoda</span>
      <span class="meter"><i></i><i></i><i></i></span><span class="rung__state">не доказано</span></div>
    <div class="rung rung--0"><span class="rung__step">Ступень 4</span><span class="rung__q">Возвращаются?</span>
      <span class="rung__fact">нет данных</span>
      <span class="rung__note">удержание 2.0 не снималось ни разу. От него зависит всё остальное</span>
      <span class="meter"><i></i><i></i><i></i></span><span class="rung__state">не измерено</span></div>
    <div class="rung rung--0"><span class="rung__step">Ступень 5</span><span class="rung__q">Платят?</span>
      <span class="rung__fact">2–30 ₽</span>
      <span class="rung__note">ценность установки за год по модели на чужих бенчмарках. Своих платящих по источнику не считали</span>
      <span class="meter"><i></i><i></i><i></i></span><span class="rung__state">не измерено</span></div>
  </div>
  <h3>Как это решить за шесть недель, а не спорить</h3>
  <div class="path">
    <div class="path__step"><b>Шаг 1</b>Переписать подачу под «с чем носить» и «что надеть сегодня», вынести Нить на вход</div>
    <div class="path__step"><b>Шаг 2</b>Убрать тупик на оплате: «завтра ещё бесплатно» или «открыть сейчас». Починить замер</div>
    <div class="path__step"><b>Шаг 3</b>Привести 300–500 человек почти бесплатными путями</div>
    <div class="path__step"><b>Шаг 4</b>Смотреть шесть недель, порог назвать до старта</div>
    <div class="path__gate">Порог: вернулись на 7-й день и заплатили<small>ориентир 5–7 % и 2 %, числа ставит владелец</small></div>
  </div>
  <div class="outcomes">
    <div><b>Порог взят</b>Есть основание вкладываться. Ставка на «с чем носить вещь»: там сходятся самый большой спрос и Нить. Покупки через нас в расчёт не берём, пока не увидим, что они есть.</div>
    <div><b>Порог не взят</b>Это «нет» при хорошей подаче и измеренном продукте. Его можно принять спокойно: отличие «свои вещи и вещи магазинов на своём фото» людям не важно.</div>
  </div>
</section>

<section class="answer" aria-label="Короткие ответы">
  <dl>
    <div><dt>Что такое приложение, если смотреть от спроса</dt>
      <dd>Помощник на два ежедневных вопроса: «что надеть сегодня» и «с чем носить эту вещь». Ответ собран из её собственных вещей и вещей магазинов и показан на её фото. Шкаф, примерка, коллаж и знак зодиака работают как способы дать этот ответ, сами по себе их почти не ищут.</dd></div>
    <div><dt>Кто целевая аудитория</dt>
      <dd>Четыре группы с разным поводом прийти: «есть вещь, не знаю с чем», «что надеть сегодня», «кто я по стилю» и «собрать гардероб системно». Первые две дают объём и привычку, третья даёт вход и шаринг, четвёртая платит. По зеркалу США это на 60–70 % женщины, ядро 18–34 года, у капсульного гардероба старше 45.</dd></div>
    <div><dt>Какой спрос на то, что приложение закрывает</dt>
      <dd>Большой на задачу и почти нулевой на категорию. На девять задач ниже приходится порядка миллиона запросов в месяц, из них на слова «приложение для гардероба» и «приложение стилист» меньше половины процента. В мире так же: бренды Whering и Acloset ищут в {brand_sum / cat_sum:.0f} раз чаще, чем саму категорию. Значит аудиторию приводит не поиск категории, а ответ на её вопрос там, где она его задаёт.</dd></div>
  </dl>
</section>

<section>
  <h2>Спрос по задачам, Россия</h2>
  <p>Запросов в месяц в Яндексе. Там, где снята динамика, взято среднее за последние 12 месяцев, иначе октябрь 2026. Фразы внутри строки частично пересекаются, поэтому это порядок величины, а не сумма.</p>
  <div class="bars">{bars()}</div>
  <p class="note">Из подсчёта убран шум: «стилист» без уточнения ({k(tot("стилист"))} в месяц) это в основном парикмахеры и имена, «примерка онлайн» это диски для машин и причёски, «мудборд» это школьные задания и интерьеры, «нечего надеть» это песня.</p>
</section>

<section>
  <h2>Что из этого закрывает продукт</h2>
  <div class="scroll"><table>
    <thead><tr><th>Задача</th><th class="num">В месяц</th><th>Чем отвечает SWAP</th><th>Попадание</th><th>Что видно из данных</th></tr></thead>
    <tbody>{fit_rows()}</tbody>
  </table></div>
  <p>Попадание по смыслу сильное почти везде. Разрыв в другом: самые большие задачи обслуживают Нить и «Сегодня», а в названии, сторах и первом экране лендинга стоят слова про гардероб и шкаф, у которых спроса меньше всего.</p>
</section>

<section>
  <h2>Четыре группы аудитории</h2>
  <div class="segs">
    <div class="seg"><h3>Есть вещь, не знаю с чем</h3>
      <div class="size">{k(avg12("с чем носить"))} <small>запросов в месяц</small></div>
      <ul><li>Ищет под конкретную вещь или цвет: юбка {k(tail("с чем носить", "с чем носить юбку"))}, брюки {k(tail("с чем носить", "с чем носить брюки"))}, коричневый {k(tail("с чем носить", "с чем носить коричневый"))}.</li>
      <li>90 % с телефона. Пики в марте и октябре, когда меняют гардероб.</li>
      <li>Ей нужен готовый образ с этой вещью, и недостающее она готова купить. Здесь сходятся Нить, Шкаф и партнёрская лента.</li></ul></div>
    <div class="seg"><h3>Что надеть сегодня</h3>
      <div class="size">{k(avg12("что надеть"))} <small>запросов в месяц</small></div>
      <ul><li>Не меньше {k(weather)} про погоду и «сегодня»: «что надеть в +3», «погода что надеть».</li>
      <li>90 % с телефона, пик в декабре. Спрашивают и Алису: «алиса что надеть сегодня».</li>
      <li>Это привычка, а не покупка. Ровно под неё сделан экран «Сегодня» и утренний пуш.</li></ul></div>
    <div class="seg"><h3>Кто я по стилю</h3>
      <div class="size">{k(avg12("цветотип") + avg12("тип фигуры") + tot("кибби"))} <small>запросов в месяц</small></div>
      <ul><li>Цветотип {k(avg12("цветотип"))} и растёт на {yoy("цветотип"):.0%} за год, тип фигуры {k(avg12("тип фигуры"))}, кибби {k(tot("кибби"))}.</li>
      <li>Хотят тест и ответ по фото: «цветотип по фото» {k(tail("цветотип", "цветотип по фото"))}, «тест на цветотип» {k(tail("цветотип", "тест на цветотип"))}.</li>
      <li>По США самая молодая группа, 18–24. В продукте под неё есть только коллаж, цветотипа нет.</li></ul></div>
    <div class="seg"><h3>Собрать гардероб системно</h3>
      <div class="size">{k(avg12("капсульный гардероб") + avg12("базовый гардероб") + tot("капсула одежды") + avg12("разбор гардероба"))} <small>запросов в месяц</small></div>
      <ul><li>Капсульный и базовый гардероб, разбор шкафа. Всплеск в январе: {k(max(int(r["count"]) for r in W["dynamics"]["капсульный гардероб"]))} по «капсульному гардеробу».</li>
      <li>По США самая взрослая группа, пик 45–64, женщин 72 %.</li>
      <li>Маленькая, но именно она платит стилистам. Ей нужен Шкаф как инструмент и разбор от человека или Нити.</li></ul></div>
  </div>
  <p class="note">Кого в аудитории больше, чем мы считаем. Мужчины: «как одеться мужчине» {k(men)} против {k(women)} у женских формулировок, в США мужчин 35–45 % по всем задачам. Школьники: «в чём пойти в школу» {k(school)} в месяц. Первых продукт не обслуживает по решению, вторых по возрасту 18+.</p>
</section>

<section>
  <h2>Куда движется спрос</h2>
  <p>Яндекс, Россия, ноябрь 2024 — октябрь 2026. Число под графиком это среднее за последние 12 месяцев и изменение к предыдущему году.</p>
  <div class="sparks">
    {spark("с чем носить")}{spark("что надеть")}{spark("цветотип")}{spark("подобрать образ")}
    {spark("ии стилист")}{spark("приложение для гардероба")}{spark("капсульный гардероб")}{spark("базовый гардероб")}
    {spark("стилист онлайн")}{spark("нейросеть одежда")}
  </div>
  <p>Растёт всё, где ответ даёт машина: «ии стилист» за год вырос с {fmt(round(sum(int(r["count"]) for r in W["dynamics"]["ии стилист"][:11]) / 11))} до {fmt(avg12("ии стилист"))} запросов в месяц, «подобрать образ» на {yoy("подобрать образ"):.0%}, «приложение для гардероба» на {yoy("приложение для гардероба"):.0%}. Падает то, где нужно разбираться самой: «базовый гардероб» {yoy("базовый гардероб"):.0%}, «стилист онлайн» {yoy("стилист онлайн"):.0%}. Любопытство к нейросетям для одежды само по себе уже остывает.</p>
</section>

<section>
  <h2>Зеркало: тот же спрос на английском</h2>
  <p>Google по России объёмов не отдаёт, поэтому сравнение идёт по структуре, а не по числам. Она совпадает: большой вопрос «что надеть», большая самодиагностика, крошечная категория приложений, ноль у зодиака.</p>
  <div class="scroll"><table>
    <thead><tr><th>Яндекс, Россия</th><th class="num">В месяц</th><th>Google</th><th class="num">США</th><th class="num">Мир</th></tr></thead>
    <tbody>{mirror_rows()}</tbody>
  </table></div>
  <div class="duo">
    <div><div class="big">{fmt(brand_sum)} против {fmt(cat_sum)}</div>
      <p>Запросов в месяц по миру: шесть брендов (Whering, Acloset, Indyx, Alta, Stylebook, Cladwell) против шести названий категории вроде wardrobe app и digital closet. Категорию создали бренды и ролики, а не поиск.</p></div>
    <div><div class="big">{tot("капсульный гардероб") / tot("цветотип"):.0%} против {sv("US", "capsule wardrobe") / sv("US", "color analysis"):.0%}</div>
      <p>Отношение «капсульного гардероба» к «цветотипу» в России и в США. У нас идея гардероба как системы развита в разы слабее, а интерес к типологиям сильнее.</p></div>
  </div>
  <h3>Пол и возраст, США</h3>
  <p>Индекс по клик-стриму DataForSEO: 100 у возрастной группы, которая ищет чаще всех. Доля женщин посчитана из двух индексов и приблизительна. По России таких данных нет.</p>
  <div class="scroll"><table>
    <thead><tr><th>Запрос</th><th class="num">Женщины</th><th>18–24</th><th>25–34</th><th>35–44</th><th>45–54</th><th>55–64</th></tr></thead>
    <tbody>{demo_rows()}</tbody>
  </table></div>
</section>


<section>
  <h2>Кто уже это делает</h2>
  <p>Один в один такого продукта нет. По частям есть всё: шкаф с 2009 года, образ на день с 2016, ИИ-стилист и примерка с 2025. Ближе всех по набору Alta в США, а в России Lamoda, которая собирает то же самое вокруг собственного каталога.</p>
  <div class="waves">
    <div class="wave"><small>2009–2017</small><b>Органайзеры шкафа</b>Stylebook, Pureple, GetWardrobe, Cladwell. Сфотографируй всё и собирай образы руками. Живы, но не растут или падают.</div>
    <div class="wave"><small>2020–2021</small><b>Шкаф как соцсеть</b>Whering, Acloset, Indyx. Бесплатно, для молодых, рост через ролики и сообщество. Acloset и Indyx ещё растут, Whering вышла на плато. Деньги ищут в ресейле, данных и живых стилистах.</div>
    <div class="wave"><small>с 2025</small><b>ИИ-стилист с примеркой</b>Alta, Daydream, Lamoda, Doji. Отвечает машина, показывает на тебе, ведёт к покупке. Растут быстрее всех и получают инвестиции. Сюда относится SWAP 2.0.</div>
  </div>
  <h3>Кто сколько весит и куда движется</h3>
  <p>Оценки в сторах США как нижняя граница базы. Поиск бренда в Google по миру в месяц и его изменение как признак интереса. Движение поставлено по одному правилу: больше 10 % за последний год в любую сторону.</p>
  <div class="scroll"><table>
    <thead><tr><th>Приложение</th><th>Что делает</th><th class="num">Оценок Google Play</th><th class="num">Оценок App Store</th><th class="num">Ищут бренд, мир</th><th>За год</th><th>Что известно</th></tr></thead>
    <tbody>{rival_rows()}</tbody>
  </table></div>
  <p class="note">В России чужие бренды ищут мало: Whering {fmt(ru_brand("whering"))} раз в месяц в Яндексе, Acloset {fmt(ru_brand("acloset"))}, GetWardrobe {fmt(ru_brand("getwardrobe"))}, «ламода стилист» {fmt(ru_brand("ламода стилист"))}. Сильного имени в категории у нас нет ни у кого. Закрылись: Finery в 2019 (автогардероб по чекам из почты, без модели заработка) и Google Doppl 30.04.2026 (примерка, через десять месяцев после запуска, один источник).</p>
  <h3>Кто что закрывает</h3>
  <div class="scroll"><table class="matrix">
    <thead><tr><th>Приложение</th>{"".join(f"<th>{f}</th>" for f in FEATS)}<th class="num">Полных</th></tr></thead>
    <tbody>{matrix_rows()}</tbody>
  </table></div>
  <div class="legend"><span><i class="dot dot--2"></i>есть</span><span><i class="dot dot--1"></i>частично: примерка на аватаре, только свой каталог, в разработке</span><span><i class="dot dot--0"></i>нет или не найдено</span></div>
  <p class="note">Таблица собрана по описаниям в сторах и прессе на осень 2026, функции у всех меняются. У Lamoda «частично» в шкафу значит только вещи, купленные у неё.</p>
  <div class="duo">
    <div><h3>Что это значит для нас</h3>
      <p>Весь набор целиком на русском не собрал никто. Но незанятость держится на одном отличии: свои вещи и вещи разных магазинов вместе, на своём фото. Lamoda этого не сделает по своей природе, Alta не придёт в Россию, GetWardrobe не умеет примерку и магазины.</p></div>
    <div><h3>Чего ни у кого не получилось</h3>
      <p>Заработать подпиской на гардероб. Cladwell упёрся в потолок, Stylebook остался утилитой за пять долларов, Whering с миллионами людей не показывает выручку, Alta бесплатна и берёт комиссию с покупок. Деньги категории лежат в покупке недостающего и в живом стилисте. На комиссию с покупок мы пока не рассчитываем: неизвестно, будут ли через нас покупать.</p></div>
  </div>
</section>

<section>
  <h2>Что из этого следует</h2>
  <ol class="moves">
    <li><b>Подача от вопроса, а не от категории.</b> «С чем носить» и «что надеть сегодня» это формулировки самой аудитории. «Гардероб» и «шкаф» годятся как объяснение, как это устроено, но не как первая строка в сторах, на лендинге и в роликах.</li>
    <li><b>Нить недооценена.</b> Она отвечает на самый большой и самый быстрорастущий спрос, а стоит за экраном «Сегодня» и ограничена пятью бесплатными ответами. Вопрос «с чем носить эту вещь» из карточки вещи и из ленты может быть главным входом.</li>
    <li><b>Цветотип и тип фигуры это вход, которого у нас нет.</b> Спрос в десятки раз больше, чем на приложение для гардероба, аудитория молодая, результатом делятся. Как удержание типология не работает, как первая минута и повод рассказать подруге работает.</li>
    <li><b>Знак зодиака и коллаж не приводят людей из поиска.</b> Это контент для канала и шаринга. Мерить их стоит репостами и приходом по ссылке, а не ждать, что их будут искать.</li>
    <li><b>Примерка это аргумент, а не повод.</b> Её ищут внутри Lamoda и Wildberries. У нас она сильна тем, что работает на вещах из разных магазинов и на своих, и так её и стоит подавать.</li>
    <li><b>Платит четвёртая группа.</b> «Собрать гардероб» маленькая, взрослая и привыкла платить стилисту. Доступ на 30 дней логичнее продавать ей как разбор и капсулу, чем всем подряд как лимит на примерки.</li>
  </ol>
</section>

<footer>
  <b>Как читать эти числа</b>
  <ul>
    <li>Яндекс Wordstat считает показы по всем запросам, где есть слова фразы, во всех формах. Это не число людей, и соседние фразы пересекаются.</li>
    <li>Яндекс это большая часть поиска в России, но не весь. Поиск внутри маркетплейсов, Telegram и коротких видео, где одежду ищут чаще всего, сюда не попадает.</li>
    <li>Google Ads округляет объёмы до корзин и склеивает близкие запросы, поэтому «what to wear» и «outfit ideas» показывают одно и то же число. Скачки больше чем в десять раз за год в выгрузке это смена склейки, в выводах они не использованы.</li>
    <li>Возраст и пол есть только по США. Перенос на Россию это допущение, а не замер.</li>
    <li>Сырые данные и скрипты сбора: <code>docs/research/audience-demand-2026-11-15/</code>. Wordstat: 59 фраз, динамика по 20. DataForSEO: 94 фразы в трёх географиях, расход $0,28.</li>
  </ul>
</footer>
</div>
"""
(HERE / "audience.html").write_text(PAGE)
print("ok", len(PAGE), "jobs:", [(j[0], j[1]) for j in JOBS], "brand/cat", brand_sum, cat_sum, "weather", weather, "sum", sum(j[1] for j in JOBS))
