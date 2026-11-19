"""Макеты «Фаза 4»: вход и анкета «Твой мудборд» v4 по тесту 4 (владелец 18.11, бриф BRIEF.md).

Запуск: python3 build_mockups6.py. Пишет Mb4*.dc.html и картинки mood4/ в исходники холста и ставит ряд
«Фаза 4» под рядом «Фаза 3». Существующие артборды не меняет. Система — как у фазы 3 (сборщик
docs/research/audience-demand-2026-11-15/build_mockups5.py, его помощники импортируются). Тексты анкеты —
из теста 4 без смысловых правок; длинное тире заменено (правило текстов приложения).
"""

import importlib.util
import json
import pathlib
import shutil

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "m5", HERE.parent / "audience-demand-2026-11-15/build_mockups5.py"
)
m5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m5)  # type: ignore[union-attr]

SRC, TOOLS = m5.SRC, m5.TOOLS
INK, MUTED, ACCENT, LINE, CARD, PAPER = m5.INK, m5.MUTED, m5.ACCENT, m5.LINE, m5.CARD, m5.PAPER
H1, SUB, BTN = m5.H1, m5.SUB, m5.BTN
page, topbar, primary, secondary, textlink, ask_card = (
    m5.page, m5.topbar, m5.primary, m5.secondary, m5.textlink, m5.ask_card,
)
MODEL = m5.FRAME_ON_HER  # готовая модель холста — вместо фото участницы в слотах

STYLES = {
    "T05": ("Нежная романтика", ["пудровый", "лавандовый", "платье в цветочек", "блуза с бантом", "кружево",
                                 "органза", "цветущий сад", "нежность"], ["#eccfd3", "#c9b6e4", "#f3efe6", "#ffffff"]),
    "T22": ("Нулевые (Y2K)", ["розовый", "голубой", "серебро", "укороченный топ на бретелях", "мини-юбка",
                              "джинсы с низкой посадкой", "блестящий трикотаж", "ночная вечеринка", "игривость"],
            ["#f4c2d0", "#bfe0ee", "#c9ccd1", "#ffffff"]),
}
REACT = ["Да, моё", "Нравится, но не носила", "Под настроение", "Частично", "Нет"]
BOARDS = [
    ("Pink Champagne", "Солнечная героиня нулевых: розовое, голубое, серебро, вечер у бассейна."),
    ("La Dolce Vita", "Итальянская кинозвезда: вишнёвый атлас, терраса над морем."),
    ("After Midnight", "Вечерний гламур: изумрудный бархат, пайетки, ночной город."),
]


def h1(text: str, top: int = 12) -> str:
    return f'<h1 style="{H1}; margin-top: {top}px">{text}</h1>'


def sub(text: str, top: int = 8) -> str:
    return f'<p style="{SUB}; margin-top: {top}px">{text}</p>'


def chip(label: str, state: str = "") -> str:
    """state: '' / 'on' (залит) / 'no' (пунктир, зачёркнуто) / 'pick' (выбран вариант ответа)."""
    base = "display: inline-flex; align-items: center; min-height: 36px; padding: 0 13px; border-radius: 18px; font-size: 14px; line-height: 18px; text-decoration: none"
    if state == "on":
        sty = f"background: {ACCENT}; color: #fff; font-weight: 600"
    elif state == "no":
        sty = f"background: transparent; color: {MUTED}; box-shadow: inset 0 0 0 1.5px {INK}; border: 0; text-decoration: line-through; outline: 1px dashed {INK}; outline-offset: -1px"
    elif state == "pick":
        sty = f"background: {INK}; color: #fff; font-weight: 600"
    else:
        sty = f"background: {CARD}; color: {INK}; box-shadow: inset 0 0 0 1px {LINE}"
    return f'<a href="#" style="{base}; {sty}">{label}</a>'


def chips(items: list[tuple[str, str]], top: int = 10) -> str:
    return f'<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: {top}px">' + "".join(chip(a, b) for a, b in items) + "</div>"


def dots(n: int, cur: int, top: int = 10) -> str:
    return (
        f'<div style="display: flex; justify-content: center; gap: 6px; margin-top: {top}px">'
        + "".join(
            f'<span style="width: {18 if i == cur else 6}px; height: 6px; border-radius: 3px; background: {INK if i == cur else "#d8c9cf"}"></span>'
            for i in range(n)
        )
        + "</div>"
    )


def progress(frac: float) -> str:
    return (
        f'<div style="height: 4px; border-radius: 2px; background: #e4d8dd; margin-top: 2px">'
        f'<div style="width: {frac * 100:.0f}%; height: 4px; border-radius: 2px; background: {INK}"></div></div>'
    )


# ── Г1. Старт ─────────────────────────────────────────────────────────────────────────────────


def start() -> str:
    fan = (
        '<div style="position: relative; height: 330px; margin: 18px -24px 0">'
        + "".join(
            f'<img src="mood4/b{i}.jpg" alt="" style="position: absolute; top: {t}px; left: {l}px; width: 176px; height: 220px; '
            f'object-fit: cover; border-radius: 16px; transform: rotate({r}deg); box-shadow: 0 16px 34px -18px rgba(39,33,40,.55)">'
            for i, l, t, r in ((2, 22, 46, -8), (3, 192, 46, 8), (1, 107, 24, 0))
        )
        + "</div>"
    )
    body = (
        fan
        + h1("Мудборд, в котором хочется оказаться", 6)
        + sub("Покажу стили по одному: название и несколько слов. Скажи, твой ли это стиль. Слова можно отметить: одно нажатие «да», второе «нет».")
        + f'<p style="margin: 12px 0 0; font-size: 14px; line-height: 19px; color: {MUTED}">28 стилей, пара вопросов о себе и что ты носишь, около 6 минут. В конце три фото, их можно пропустить.</p>'
        + primary("Начать", "auto")
    )
    return page("Вход v4: старт", body, pad="54px 24px 34px")


# ── Г2. Стиль ─────────────────────────────────────────────────────────────────────────────────


def style(code: str, pos: int, marks: dict[str, str], pick: str = "") -> str:
    name, words, pal = STYLES[code]
    palette = (
        '<div style="display: flex; gap: 8px; margin-top: 10px">'
        + "".join(f'<span style="width: 24px; height: 24px; border-radius: 12px; background: {c}; box-shadow: inset 0 0 0 1px rgba(39,33,40,.15)"></span>' for c in pal)
        + "</div>"
    )
    strip = (
        '<div style="margin: 14px -24px 0; padding-left: 24px; overflow: hidden; white-space: nowrap">'
        f'<img src="mood4/{code}.jpg" alt="Четыре образа в стиле «{name}»" style="display: block; height: 220px; width: auto; border-radius: 16px">'
        "</div>"
    )
    word_chips = chips([(w, marks.get(w, "")) for w in words], 10).replace("gap: 8px", "gap: 6px", 1)
    react = (
        f'<p style="margin: 12px 0 0; font-size: 15px; line-height: 20px; font-weight: 600">Это твой стиль?</p>'
        '<div style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; margin-bottom: 12px">'
        + "".join(chip(r, "pick" if r == pick else "") for r in REACT)
        + "</div>"
    )
    nxt = (
        f'<a href="#" style="{BTN}; margin-top: auto; background: #232323; color: #fff; opacity: {1 if pick else 0.35}">Дальше</a>'
    )
    body = (
        topbar(f"Стиль {pos} из 28")
        + progress(pos / 28)
        + h1(name, 14)
        + palette
        + strip
        + dots(4, 0, 8)
        + word_chips
        + react
        + nxt
    )
    return page(f"Вход v4: стиль {pos} из 28", body, pad="48px 24px 30px")


# ── Г3. Половина ──────────────────────────────────────────────────────────────────────────────


def half() -> str:
    body = (
        topbar("Стиль 14 из 28")
        + progress(0.5)
        + '<div style="flex: 1; display: flex; flex-direction: column; justify-content: center">'
        + h1("Половина позади", 0)
        + sub("Ещё 14 стилей, около двух минут. Чем больше отметишь, тем точнее мудборды попадут в тебя.")
        + "</div>"
        + primary("Продолжить", "0")
    )
    return page("Вход v4: половина стилей", body, pad="48px 24px 34px")


# ── Г4. О себе ────────────────────────────────────────────────────────────────────────────────


QS = [
    ("Когда ты чувствуешь себя наиболее собой, тебе ближе:", 2,
     ["живая, открытая, лёгкая", "сексуальная и уверенная", "спокойная и собранная", "нежная и мягкая", "свободная и немного дикая"],
     {"нежная и мягкая", "живая, открытая, лёгкая"}),
    ("Когда ты хочешь произвести впечатление, тебе приятнее выглядеть как:", 2,
     ["очень красивая и женственная", "яркая и запоминающаяся", "сексуальная, но без очевидной демонстративности",
      "необычная и интересная", "спокойная, дорогая, собранная"], {"очень красивая и женственная"}),
    ("Что тебе важнее в одежде в обычной жизни?", 2,
     ["чтобы было удобно и легко двигаться", "чтобы подчёркивало фигуру", "чтобы выглядело красиво даже без усилий",
      "чтобы было что-то необычное", "чтобы одежда не отвлекала от жизни"], set()),
]


def about() -> str:
    blocks = ""
    for i, (q, mx, opts, on) in enumerate(QS):
        hint = "до двух" if mx == 2 else "один ответ"
        blocks += (
            f'<p style="margin: {18 if i else 14}px 0 0; font-size: 16px; line-height: 21px; font-weight: 600">{q} '
            f'<span style="font-weight: 400; color: {MUTED}; font-size: 14px">{hint}</span></p>'
            + chips([(o, "pick" if o in on else "") for o in opts], 8)
        )
    fade = (
        '<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 150px; '
        f'background: linear-gradient(rgba(243,238,231,0), {PAPER} 45%); display: flex; align-items: flex-end; padding: 0 24px 30px">'
        f'<a href="#" style="{BTN}; flex: 1; background: #232323; color: #fff">Дальше</a></div>'
    )
    body = topbar("О себе · 1 из 7") + h1("Несколько вопросов", 6) + blocks + fade
    return page("Вход v4: о себе", body, pad="48px 24px 34px")


# ── Г5. Границы ───────────────────────────────────────────────────────────────────────────────


COLORS = [("белый", "#ffffff"), ("молочный", "#f3efe6"), ("бежевый", "#d9c4a3"), ("чёрный", "#111111"),
          ("розовый", "#f4c2d0"), ("голубой", "#a9d3ec"), ("бордовый", "#5c1626"), ("изумрудный", "#0f6b4f")]


def limits() -> str:
    def row(title: str, opts: list[str], on: set[str], single: bool = False) -> str:
        hint = " <span style=\"font-weight: 400; color: " + MUTED + "; font-size: 14px\">один</span>" if single else ""
        return (
            f'<p style="margin: 16px 0 0; font-size: 16px; line-height: 21px; font-weight: 600">{title}{hint}</p>'
            + chips([(o, "pick" if o in on else "") for o in opts], 8)
        )

    lens = ["мини", "до колена", "миди", "в пол", "не ношу"]
    swatch = (
        '<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px">'
        + "".join(
            f'<a href="#" style="display: inline-flex; align-items: center; gap: 6px; min-height: 38px; padding: 0 12px 0 8px; border-radius: 19px; '
            f'text-decoration: none; font-size: 14px; color: {"#fff" if n in ("розовый", "голубой") else INK}; '
            f'background: {INK if n in ("розовый", "голубой") else CARD}; box-shadow: inset 0 0 0 1px {LINE}">'
            f'<span style="width: 20px; height: 20px; border-radius: 10px; background: {c}; box-shadow: inset 0 0 0 1px rgba(39,33,40,.2)"></span>{n}</a>'
            for n, c in COLORS
        )
        + "</div>"
    )
    fade = (
        '<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 130px; '
        f'background: linear-gradient(rgba(243,238,231,0), {PAPER} 45%); display: flex; align-items: flex-end; padding: 0 24px 30px">'
        f'<a href="#" style="{BTN}; flex: 1; background: #232323; color: #fff">Дальше</a></div>'
    )
    body = (
        topbar("Что ты носишь")
        + h1("Границы", 6)
        + sub("Мудборды будут в этих рамках.", 6)
        + row("Юбки какой длины носишь", lens, {"мини"})
        + row("Платья какой длины носишь", lens, {"мини", "до колена", "миди", "в пол"})
        + row("Каблук", ["без каблука", "низкий устойчивый", "средний", "высокий", "неважно"], {"низкий устойчивый"}, True)
        + row("Украшения", ["серебро", "золото", "и то и другое"], {"и то и другое"}, True)
        + f'<p style="margin: 16px 0 0; font-size: 16px; line-height: 21px; font-weight: 600">Цвета, которые хочешь видеть на себе</p>'
        + swatch
        + fade
    )
    return page("Вход v4: границы", body, pad="48px 24px 34px")


# ── Г6. Фото ──────────────────────────────────────────────────────────────────────────────────


FACE = (
    '<svg width="54" height="64" viewBox="0 0 54 64" aria-hidden="true"><ellipse cx="27" cy="26" rx="15" ry="19" fill="none" '
    'stroke="#b9a5ad" stroke-width="2" stroke-dasharray="4 4"/><path d="M6 64c3-12 11-18 21-18s18 6 21 18" fill="none" '
    'stroke="#b9a5ad" stroke-width="2" stroke-dasharray="4 4"/></svg>'
)
FACE34 = FACE.replace('cx="27"', 'cx="30"').replace('rx="15"', 'rx="13"')
BODY = (
    '<svg width="40" height="92" viewBox="0 0 64 132" aria-hidden="true"><circle cx="32" cy="14" r="11" fill="none" stroke="#b9a5ad" '
    'stroke-width="3" stroke-dasharray="5 5"/><path d="M14 40 Q32 28 50 40 L54 86 Q46 90 44 132 L36 132 L32 96 L28 132 L20 132 Q18 90 10 86 Z" '
    'fill="none" stroke="#b9a5ad" stroke-width="3" stroke-dasharray="5 5"/></svg>'
)


def slot(label: str, icon: str, filled: str = "") -> str:
    inner = (
        f'<img src="{MODEL}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: {filled}">'
        '<span style="position: absolute; right: 6px; top: 6px; width: 22px; height: 22px; border-radius: 11px; background: #232323; '
        'color: #fff; font-size: 13px; display: flex; align-items: center; justify-content: center">✓</span>'
        if filled
        else f'{icon}<span style="position: absolute; right: 8px; bottom: 8px; width: 26px; height: 26px; border-radius: 13px; '
        f'background: {INK}; color: #fff; font-size: 18px; line-height: 26px; text-align: center">+</span>'
    )
    return (
        '<a href="#" style="flex: 1; display: flex; flex-direction: column; gap: 6px; text-decoration: none; color: ' + INK + '">'
        f'<span style="position: relative; height: 140px; border-radius: 16px; overflow: hidden; background: {CARD}; '
        f'box-shadow: inset 0 0 0 1px {LINE}; display: flex; align-items: center; justify-content: center">{inner}</span>'
        f'<b style="font-size: 13px; line-height: 17px; text-align: center">{label}</b></a>'
    )


def photo(filled: bool) -> str:
    slots = (
        '<div style="display: flex; gap: 10px; margin-top: 18px">'
        + slot("Лицо прямо", FACE, "50% 8%" if filled else "")
        + slot("Лицо в повороте", FACE34, "40% 10%" if filled else "")
        + slot("В полный рост", BODY, "50% 40%" if filled else "")
        + "</div>"
    )
    tips = f'<p style="margin: 10px 0 0; font-size: 13px; line-height: 18px; color: {MUTED}">Дневной свет, без очков и фильтров. На фото только ты.</p>'
    # Владелец 19.11: отдельной галки нет, все согласия — одной галкой при входе по номеру.
    consent = ""  # владелец 19.11: и строки про получателя на экране не нужно
    main = (
        f'<a href="#" style="{BTN}; margin-top: auto; background: #232323; color: #fff; opacity: {1 if filled else 0.35}">Нарисовать с моими фото</a>'
    )
    body = (
        topbar("Твои фото")
        + h1("Нарисую тебя на мудбордах", 6)
        + sub("Три фото, и на каждом мудборде будешь ты. Можно без них: тогда мудборды будут без тебя.")
        + slots
        + tips
        + consent
        + main
        + textlink("Нарисовать без фото")
    )
    return page("Вход v4: фото" + (" добавлены" if filled else ""), body, pad="48px 24px 26px")


# ── Г7. Ожидание ──────────────────────────────────────────────────────────────────────────────


def wait() -> str:
    rows = ""
    for i, (title, line) in enumerate(BOARDS):
        thumb = (
            f'<span class="ob-pulse" style="flex: none; width: 64px; height: 80px; border-radius: 12px; background: #e3dbd3"></span>'
        )
        rows += (
            f'<div style="display: flex; gap: 12px; align-items: center; padding: 10px 0; {"border-top: 1px solid " + LINE if i else ""}">'
            f'{thumb}<span style="flex: 1; min-width: 0"><b style="display: block; font-size: 16px; line-height: 21px">{title}</b>'
            f'<span style="display: block; margin-top: 2px; font-size: 13px; line-height: 18px; color: {MUTED}">{line}</span></span></div>'
        )
    body = (
        topbar("", "", back=False)
        + h1("Рисую три мудборда", 0)
        + sub("Около минуты. Можно уйти, пришлю, когда будут готовы.")
        + f'<div style="margin-top: 16px">{rows}</div>'
        + m5.CITY
    )
    return page("Вход v4: рисую три мудборда, замыслы готовы", body, pad="54px 24px 34px")


# ── Г8. Три мудборда ──────────────────────────────────────────────────────────────────────────


def result(prefix: str, boards: list[tuple[str, str]], note: str = "") -> str:
    car = (
        '<div style="position: relative; height: 382px; margin: 14px -24px 0">'
        f'<img src="mood4/{prefix}2.jpg" alt="" style="position: absolute; left: -238px; top: 18px; width: 276px; height: 345px; object-fit: cover; border-radius: 18px; opacity: .55">'
        f'<img src="mood4/{prefix}1.jpg" alt="Мудборд «{boards[0][0]}»" style="position: absolute; left: 48px; top: 0; width: 294px; height: 368px; '
        'object-fit: cover; border-radius: 20px; box-shadow: 0 18px 36px -20px rgba(39,33,40,.6)">'
        f'<img src="mood4/{prefix}3.jpg" alt="" style="position: absolute; left: 354px; top: 18px; width: 276px; height: 345px; object-fit: cover; border-radius: 18px; opacity: .55">'
        "</div>"
    )
    cap = (
        f'<p style="margin: 6px 0 0; text-align: center; font-family: Unbounded, \'Golos Text\', sans-serif; font-weight: 800; font-size: 18px; line-height: 23px">{boards[0][0]}</p>'
        f'<p style="margin: 4px 0 0; text-align: center; font-size: 14px; line-height: 19px; color: {MUTED}">{boards[0][1]}</p>'
    )
    extra = f'<p style="margin: 8px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: {MUTED}">{note}</p>' if note else ""
    body = (
        topbar("", "", back=False)
        + h1("Твои мудборды", 0)
        + car
        + dots(3, 0, 10)
        + cap
        + extra
        + primary("Смотреть образы", "auto")
        + textlink("Нарисовать ещё три")
    )
    return page("Вход v4: три мудборда" + (" без фото" if note else ""), body, pad="54px 24px 22px")


NOPHOTO_BOARDS: list[tuple[str, str]] = []  # заполняется из прогона без фото (out6_nophoto)

OUT: dict[str, tuple[str, str]] = {}


def build_out() -> None:
    OUT.update({
        "Mb4Start.dc.html": ("Г1 · Старт: что будет и сколько займёт", start()),
        "Mb4Style.dc.html": ("Г2 · Стиль 3 из 28: крупно, листается вбок", style("T05", 3, {})),
        "Mb4StyleMarked.dc.html": (
            "Г2′ · Стиль: слова «да»/«нет», выбран ответ",
            style("T22", 9, {"розовый": "on", "серебро": "on", "мини-юбка": "on", "ночная вечеринка": "no"}, "Да, моё"),
        ),
        "Mb4Half.dc.html": ("Г3 · Половина: 14 из 28", half()),
        "Mb4About.dc.html": ("Г4 · О себе: 7 вопросов чипами", about()),
        "Mb4Limits.dc.html": ("Г5 · Границы: что ты носишь", limits()),
        "Mb4Photo.dc.html": ("Г6 · Три фото, всё можно пропустить", photo(False)),
        "Mb4PhotoFilled.dc.html": ("Г6′ · Фото добавлены", photo(True)),
        "Mb4Wait.dc.html": ("Г7 · Ожидание: замыслы через ~10 с, город", wait()),
        "Mb4Result.dc.html": ("Г8 · Три мудборда листаются вбок", result("b", BOARDS)),
    })
    if NOPHOTO_BOARDS:
        OUT["Mb4ResultNoPhoto.dc.html"] = (
            "Г8′ · Без фото: образы выкладкой",
            result("n", NOPHOTO_BOARDS, "Добавишь фото в профиле, и следующие будут с тобой."),
        )


def assets() -> None:
    from PIL import Image

    d = SRC / "mood4"
    d.mkdir(exist_ok=True)
    img = pathlib.Path("/private/tmp/claude-501/-Users-bob-work-swapswap/a14704d4-5d94-4020-9d48-779401c3f6fd/scratchpad")
    for code in STYLES:
        im = Image.open(img / f"moodtest4/img/{code}.jpg").convert("RGB")
        im.thumbnail((900, 900))
        im.save(d / f"{code}.jpg", quality=82)
    for prefix, run in (("b", "out3"), ("n", "out6_nophoto")):
        for i in (1, 2, 3):
            p = img / f"spike/{run}/board{i}.png"
            if p.exists():
                im = Image.open(p).convert("RGB")
                im.thumbnail((640, 800))
                im.save(d / f"{prefix}{i}.jpg", quality=80)


def main() -> None:
    import sys

    if len(sys.argv) > 1:  # названия трёх замыслов без фото: «Название|строка» ×3
        for a in sys.argv[1:]:
            t, line = a.split("|", 1)
            NOPHOTO_BOARDS.append((t, line))
    assets()
    build_out()
    canvas_path = SRC / "canvas.json"
    backup = TOOLS / "canvas.before-p4.json"
    if not backup.exists():
        shutil.copy(canvas_path, backup)
    for name, (_t, html) in OUT.items():
        (SRC / name).write_text(html)
    canvas = json.loads(canvas_path.read_text())
    y = canvas["boards"]["Onb3Deck.dc.html"]["y"] + 844 + 250
    canvas["notes"]["p4_title"] = {
        "x": 0, "y": y - 190, "kind": "title1",
        "text": "Фаза 4: вход и анкета «Твой мудборд» v4 по тесту 4, три мудборда через OpenAI (18.11)",
    }
    for n, name in enumerate(OUT):
        canvas["boards"][name] = {"x": n * 470, "y": y, "w": 390, "h": 844, "title": OUT[name][0]}
        if name not in canvas["order"]:
            canvas["order"].append(name)
    canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
    print("ok", len(OUT), "y", y)


if __name__ == "__main__":
    main()
