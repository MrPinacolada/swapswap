"""Волна 5, 22.10: коллаж мудборда до кода (`21-wave5-spec.md` шаги 6, 8, 9.4; бриф impeccable подтверждён
владельцем 22.10). Правим только названные артборды, новые — в свободных местах рамки «Стиль: состояния».

Решения брифа: реакция ♡ и 👎 значками в углу коллажа (как плитки Нити v96), «Поделиться» — единственная
заливка; ожидание — «рецепт» из её ответов по одному и кадр 2:3 в её палитре, резче по шагам; «С моим фото /
Без моего фото» — переключатель, сборку не тратит. Коллаж — настоящий Qwen Image 3 edit с текстом `mp-3` из
eval 22.10 (персона с портретом, палитра «Тёплый графит»), `mood/collage.jpg`.

Правки на месте: `MoodBuild` (M10), `MoodBuildLong` (M10′), `MoodResult` (M11), `MoodResultBottom` (M11‴),
`MoodMeh` (M11а), `MoodWordsSheet` (M11б, только подложка), `MoodPhrase` (M9), `StyleBuilding` (10в), `MoodError` (M12, тот же текст на новой основе),
`MoodShare` (M11г), `StarsShare` (Z4). Новые: `MoodConsent`, `MoodConsentNoPhoto` (M10⁰), `MoodResultZero`,
`MoodResultStale`, `MoodReport`, `MoodReportSent`, `MoodShareFace`, `MoodErrorCap` (M12″). Снят `MoodPhoto`.

Превью шеринга — настоящие картинки сервера (`backend/app/services/mood/share.py`, `render_mood` и
`render_stars` на временном коллаже), уменьшенные до 540×960: `mood/share-mood.jpg`, `mood/share-stars.jpg`.

Запуск из `canvas-src/`: `python3 tools/build_wave5_states.py swapnew`. Идемпотентен.
"""

import json
import os
import re
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")
INK, MUTED, LINE, SURF, ROSE, DIM = "#272128", "#6b5e64", "#e6d6dc", "#fdf7f9", "#9b3a57", "#b3a6ac"
HER = "/_blob/abc6db1bb16956ee6dedeeb31dccce26"  # её фото для примерки (тот же снимок, что в примерке)
COLLAGE = "mood/collage.jpg"
PALETTE = ["#F4F1EC", "#CEC8C2", "#686C70", "#393C40", "#64232E", "#B18C70"]
WORDS = "Тихий шёлк · Собранная · Тёплый графит"
CONSENT = (
    "Чтобы нарисовать коллаж с тобой, мы отправим это фото (с лицом) и ответы анкеты без имени и телефона "
    "компании Higgsfield Inc. (США). В США нет уровня защиты данных, признанного в РФ. Higgsfield может хранить "
    "фото и результат и использовать их для улучшения своих моделей, и мы не можем гарантировать удаление у них. "
    "Согласие можно отозвать в профиле."
)


def rd(name):
    return open(os.path.join(root, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


def retitle(s, title):
    return re.sub(r"<title>.*?</title>", f"<title>{title}</title>", s, count=1)


# ── каркас: шапка, подложка её палитрой и хвост — из M11 ─────────────────────────────────────

_BASE = rd("MoodResult.dc.html")
_OPEN = '<div style="position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column">'
_HEAD = _BASE[: _BASE.index(_OPEN) + len(_OPEN)]
_TAIL = _BASE[_BASE.index("</x-dc>") :]


def page(title, body, sheet_html=""):
    return retitle(_HEAD, title) + "\n" + body + "\n</div>" + sheet_html + "\n</div>\n" + _TAIL


def topbar(left="", right="Готово", href="StyleDone.dc.html", back=None):
    lhs = (
        f'<a href="{back}" aria-label="Назад" style="width: 44px; height: 44px; margin-left: -10px; display: flex; '
        f'align-items: center; justify-content: center; color: {INK}"><svg width="24" height="24" viewBox="0 0 24 24" '
        'aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; '
        'stroke-linejoin: round"><path d="M15 6l-6 6 6 6"></path></svg></a>'
        if back
        else f'<span style="font-size: 13px; line-height: 18px; font-weight: 600; color: {MUTED}">{left}</span>'
    )
    rhs = (
        f'<a href="{href}" style="display: flex; align-items: center; min-height: 44px; font-size: 15px; '
        f'font-weight: 600; text-decoration: none; color: {MUTED}">{right}</a>'
        if right
        else "<span></span>"
    )
    return (
        '<div style="display: flex; align-items: center; justify-content: space-between; margin-top: 4px; '
        f'min-height: 44px">{lhs}{rhs}</div>'
    )


def navbar(title, back, color=INK):
    """Шапка как у `Screen` в приложении (владелец 23.10: «нет паттерна, где стрелка над текстом»):
    «‹» в коробке 24×32 и заголовок 21/26 одной строкой, поля 12 сверху и снизу."""
    return (
        '<div style="position: relative; flex: none; display: flex; align-items: center; gap: 8px; '
        f'padding: 12px 0; margin-left: -4px; color: {color}"><a href="{back}" aria-label="Назад" '
        'style="flex: none; width: 24px; height: 32px; display: flex; align-items: center; color: inherit">'
        '<span aria-hidden="true" style="width: 10px; height: 10px; margin-left: 2px; box-sizing: border-box; '
        'border-bottom: 2.5px solid currentColor; border-left: 2.5px solid currentColor; transform: rotate(45deg)">'
        "</span></a><h1 style=\"margin: 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; "
        f'letter-spacing: -0.6px; font-size: 21px; line-height: 26px; white-space: nowrap; color: inherit">{title}</h1></div>'
    )


def h1(text, top=0):
    return (
        f'<h1 style="margin: {top}px 0 0; font-family: Unbounded, \'Golos Text\', system-ui, sans-serif; '
        f'font-weight: 800; letter-spacing: -0.02em; font-size: 26px; line-height: 30px; text-wrap: balance">{text}</h1>'
    )


def lead(text):
    return (
        f'<p style="margin: 8px 0 0; font-size: 15px; line-height: 21px; color: {MUTED}; text-wrap: pretty">{text}</p>'
    )


SHARE_ICON = (
    '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; '
    'stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 15V4M8 8l4-4 4 4"></path>'
    '<path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"></path></svg>'
)


def btn_fill(text, href, icon="", top=16, dark=True):
    bg, fg = ("#232323", "#ffffff") if dark else ("#F4EAEB", "#1C1B36")
    return (
        f'<a href="{href}" style="margin-top: {top}px; flex: none; height: 56px; display: flex; align-items: center; '
        f"justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; font-size: 16px; "
        f'font-weight: 600; background: {bg}; color: {fg}">{icon.format(c=fg) if icon else ""}{text}</a>'
    )


def btn_line(text, href, top=10, height=48, note="", disabled=False, strong=False):
    color = DIM if disabled else INK
    ring = "#ece0e5" if disabled else (INK if strong else LINE)
    extra = ' aria-disabled="true"' if disabled else ""
    tail = f'<span style="font-size: 13px; font-weight: 500; color: {DIM if disabled else MUTED}">{note}</span>' if note else ""
    return (
        f'<a href="{href}"{extra} style="margin-top: {top}px; flex: none; height: {height}px; display: flex; '
        f"align-items: center; justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; "
        f"font-size: 16px; font-weight: 600; background: {SURF if strong else 'transparent'}; "
        f'box-shadow: inset 0 0 0 1.5px {ring}; color: {color}">{text}{tail}</a>'
    )


# ── M11: коллаж, реакции, слова, действия ────────────────────────────────────────────────────

HEART = '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"></path>'
THUMB = (
    '<path d="M17 14V3"></path><path d="M9 18.1 10 14H4.2a2 2 0 0 1-1.9-2.6l2.3-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 '
    '2v8a2 2 0 0 1-2 2h-2.8a2 2 0 0 0-1.8 1.1L12 22a3.1 3.1 0 0 1-3-3.9Z"></path>'
)
REACT = (
    "width: 38px; height: 38px; padding: 0; border: 0; border-radius: 19px; background: #fdf7f9; "
    "box-shadow: 0 1px 2px rgba(44,42,38,.08), 0 4px 10px -4px rgba(44,42,38,.22); display: flex; "
    "align-items: center; justify-content: center"
)


def reactions():
    return (
        '<div style="position: absolute; right: 10px; top: 10px; display: flex; flex-direction: column; gap: 8px">'
        f'<a href="StyleDone.dc.html" role="button" aria-pressed="false" aria-label="Нравится" style="{REACT}">'
        f'<svg width="19" height="19" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: {INK}; '
        f'stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round">{HEART}</svg></a>'
        f'<a href="MoodMeh.dc.html" role="button" aria-label="Не очень" style="{REACT}">'
        f'<svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: {INK}; '
        f'stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round">{THUMB}</svg></a></div>'
    )


def collage(top=4):
    return (
        f'<div style="margin-top: {top}px"><span style="position: relative; display: block; width: 342px; '
        'height: 513px; border-radius: 20px; overflow: hidden; background: #ece0e5"><img src="'
        f'{COLLAGE}" alt="Коллаж мудборда" style="width: 100%; height: 100%; object-fit: cover">{reactions()}'
        "</span></div>"
    )


def ai_note(text="Иллюстрация ИИ, не точное отражение"):
    return f'<p style="margin: 8px 2px 0; font-size: 12px; line-height: 16px; color: {MUTED}">{text}</p>'


def words_and_palette():
    """Три слова; слово меняется тапом (M11б). «изменить» и точки палитры владелец убрал 21.10 —
    в волне 3 это было в коде, но не на холсте; сверка волны 5 возвращает холст к коду."""
    return (
        f'<a href="MoodWordsSheet.dc.html" style="display: block; margin-top: 12px; font-size: 22px; '
        f'line-height: 26px; font-weight: 700; color: {INK}; text-decoration: none; text-wrap: balance">{WORDS}</a>'
    )


def segment(with_photo=True, disabled=False):
    on = (
        "display: flex; align-items: center; justify-content: center; border-radius: 10px; background: #fdf7f9; "
        f"box-shadow: 0 1px 2px rgba(44,42,38,.14); font-size: 14px; font-weight: 600; color: {INK}"
    )
    off = (
        "display: flex; align-items: center; justify-content: center; border-radius: 10px; font-size: 14px; "
        f"font-weight: 500; color: {MUTED}"
    )
    a, b = (on, off) if with_photo else (off, on)
    return (
        '<div role="radiogroup" aria-label="Рисовать с моим фото" style="margin-top: 10px; flex: none; display: grid; '
        "grid-template-columns: 1fr 1fr; gap: 2px; height: 44px; padding: 3px; box-sizing: border-box; "
        f'border-radius: 13px; background: #ece0e5{"; opacity: .55" if disabled else ""}">'
        f'<span role="radio" aria-checked="{str(with_photo).lower()}" style="{a}">С моим фото</span>'
        f'<span role="radio" aria-checked="{str(not with_photo).lower()}" style="{b}">Без моего фото</span></div>'
    )


def quiet_links():
    """«Пожаловаться на коллаж» ушла со страницы в шторку 👎 (владелец 23.10)."""
    return (
        '<div style="display: flex; margin-top: 4px">'
        f'<a href="MoodResult.dc.html" style="min-height: 44px; display: flex; align-items: center; font-size: 14px; '
        f'font-weight: 600; color: {ROSE}; text-decoration: none">Вернуть прежний</a></div>'
    )


def actions(zero=False):
    share = btn_fill("Поделиться", "MoodShare.dc.html", SHARE_ICON)
    if zero:
        again = btn_line("Нарисовать иначе", "MoodResultZero.dc.html", disabled=True)
        when = (
            f'<p style="margin: 6px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: {MUTED}">'
            "Следующая пересборка 14 января</p>"
        )
        return share + again + when + segment() + quiet_links()
    again = btn_line("Нарисовать иначе", "MoodBuild.dc.html", note="· ещё 2")
    return share + again + segment() + quiet_links()


# Низ M11 — магазины и «Уточнить» — из волны 3, плотнее на 40 px, чтобы низ влез в один экран.
_BOTTOM = rd("MoodResultBottom.dc.html")
_SHOP_A = '<div style="margin-top: 22px; padding-top: 12px; border-top: 1px solid #e6d6dc">'
_SHOP_B = '<b style="display: block; margin-top: 24px; font-size: 18px; line-height: 23px">Уточнить</b>'
_LIST_A = '<div style="margin-top: 10px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden">'
SHOP = _BOTTOM[_BOTTOM.index(_SHOP_A) : _BOTTOM.index(_SHOP_B)].replace("height: 110px", "height: 88px")
_i = _BOTTOM.index(_LIST_A)
REFINE_LIST = _BOTTOM[_i : _BOTTOM.index("</div>", _i) + len("</div>")].replace("min-height: 56px", "min-height: 52px")


def relink(s, label, href):
    """Строка «Уточнить» с этим заголовком ведёт на свой экран (в волне 3 две вели на «Животное»)."""
    i = s.index(f">{label}</span>")
    a = s.rindex('<a href="', 0, i)
    j = s.index('"', a + 9)
    return s[: a + 9] + href + s[j:]


REFINE_LIST = relink(relink(relink(REFINE_LIST, "Растение", "MoodPlant.dc.html"), "Место", "MoodPlace.dc.html"), "Своя фраза", "MoodPhrase.dc.html")


def refine(zero=False):
    rebuild = (
        f'<span style="font-size: 15px; font-weight: 600; color: {DIM}">Пересобрать</span>'
        if zero
        else f'<a href="MoodBuild.dc.html" style="min-height: 44px; display: flex; align-items: center; font-size: 15px; '
        f'font-weight: 600; color: {ROSE}; text-decoration: none">Пересобрать</a>'
    )
    left = "Следующая пересборка 14 января" if zero else "Осталось 2 пересборки"
    return (
        SHOP
        + _SHOP_B
        + f'<p style="margin: 4px 0 0; font-size: 14px; line-height: 20px; color: {MUTED}">По желанию. Каждый ответ '
        "делает коллаж точнее.</p>"
        + REFINE_LIST
        + '<div style="display: flex; align-items: center; justify-content: space-between; min-height: 44px; '
        f'margin-top: 6px"><span style="font-size: 13px; line-height: 18px; color: {MUTED}">{left}</span>{rebuild}</div>'
    )


def result(offset=0, zero=False, top_extra="", note=None):
    inner = (
        navbar("Твой мудборд", "StyleDone.dc.html")
        + top_extra
        + collage()
        # Метку «Иллюстрация ИИ» владелец снял 23.10; строка — только «нарисовала без твоего фото».
        + (ai_note(note) if note else "")
        + words_and_palette()
        + actions(zero)
        + refine(zero)
    )
    return (
        f'<div style="flex: none; display: flex; flex-direction: column; margin-top: -{offset}px">{inner}</div>'
        if offset
        else inner
    )


# ── шторки ───────────────────────────────────────────────────────────────────────────────────


def sheet(label, body):
    return (
        '<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.5)"></div>'
        f'<section role="dialog" aria-label="{label}" style="position: absolute; left: 0; right: 0; bottom: 0; '
        "z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; "
        'flex-direction: column"><span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; '
        f'margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>{body}</section>'
    )


def chip(text, on=False):
    style = (
        "background: #232323; color: #fdf7f9"
        if on
        else f"background: #fdf7f9; color: {INK}; box-shadow: inset 0 0 0 1px {LINE}"
    )
    return (
        f'<button type="button" aria-pressed="{str(on).lower()}" style="height: 40px; padding: 0 14px; border: 0; '
        f'border-radius: 13px; {style}; font: inherit; font-size: 14px; font-weight: 600">{text}</button>'
    )


def meh_sheet():
    chips = "".join(
        chip(t, t == "Не моё настроение")
        for t in ("Не мои цвета", "Не моё настроение", "Как у всех", "Не похожа на себя", "Другое")
    )
    body = (
        '<b style="font-size: 20px; line-height: 26px">Что не так?</b>'
        f'<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px">{chips}</div>'
        + btn_fill("Пересобрать с учётом", "MoodBuild.dc.html")
        + '<div style="display: flex; align-items: center; justify-content: space-between; margin-top: 4px">'
        f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">Осталось 2 пересборки</span>'
        f'<a href="MoodResult.dc.html" style="min-height: 44px; display: flex; align-items: center; font-size: 15px; '
        f'font-weight: 600; color: {ROSE}; text-decoration: none">Только отметить</a></div>'
        f'<a href="MoodReport.dc.html" style="align-self: center; min-height: 44px; display: flex; align-items: center; '
        f'font-size: 14px; font-weight: 600; color: {MUTED}; text-decoration: none">Пожаловаться на коллаж</a>'
    )
    return sheet("Что не так?", body)


def radio(text, on=False, first=False):
    ring = f"border: 7px solid {INK}; background: #fdf7f9" if on else "border: 1.5px solid #b9aab1"
    sep = "" if first else f"border-top: 1px solid {LINE}; "
    return (
        f'<div role="radio" aria-checked="{str(on).lower()}" style="display: flex; align-items: center; gap: 12px; '
        f'min-height: 52px; {sep}font-size: 16px; line-height: 21px"><span aria-hidden="true" style="flex: none; '
        f'width: 22px; height: 22px; box-sizing: border-box; border-radius: 11px; {ring}"></span>{text}</div>'
    )


def report_sheet():
    rows = (
        radio("Не похожа на себя, искажена фигура", first=True)
        + radio("Неприличное")
        + radio("Чужое лицо")
        + radio("Другое", on=True)
    )
    body = (
        '<b style="font-size: 20px; line-height: 26px">Что не так с коллажем?</b>'
        f'<p style="margin: 6px 0 6px; font-size: 14px; line-height: 20px; color: {MUTED}; text-wrap: pretty">'
        "Отправлю нам коллаж и причину, чтобы разобраться.</p>"
        f'<div role="radiogroup" aria-label="Причина" style="display: flex; flex-direction: column">{rows}</div>'
        '<div style="margin-top: 4px; min-height: 84px; box-sizing: border-box; padding: 10px 14px; background: #f4ebef; '
        f'border: 1.5px solid {INK}; border-radius: 14px; font-size: 15px; line-height: 21px">На коллаже меня сделали '
        "худее, чем я есть</div>"
        f'<span style="align-self: flex-end; margin-top: 4px; font-size: 12px; line-height: 16px; color: {MUTED}">'
        "37 / 300</span>" + btn_fill("Отправить", "MoodReportSent.dc.html", top=12)
    )
    return sheet("Что не так с коллажем?", body)


def report_sent_sheet():
    body = (
        '<b style="font-size: 20px; line-height: 26px">Спасибо, разберём</b>'
        f'<p style="margin: 6px 0 0; font-size: 15px; line-height: 21px; color: {MUTED}">Такие жалобы помогают '
        "рисовать точнее.</p>" + btn_line("Готово", "MoodResult.dc.html", top=18, height=48)
    )
    return sheet("Спасибо, разберём", body)


# ── M10⁰ «Нарисовать с тобой?» ───────────────────────────────────────────────────────────────

CHECK = (
    '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #fdf7f9; '
    'stroke-width: 3; stroke-linecap: round; stroke-linejoin: round"><path d="M5 12.5l4.5 4.5L19 7"></path></svg>'
)


def app_btn(text, href, ghost=False, dim=False):
    """`Button` приложения: основная — графит 54 с радиусом 13, обводка — 1,5 цвета primaryDeep
    (как «Подходит / Другое фото» на фото онбординга). Бледная — `looksDisabled`, тап не молчит."""
    look = (
        f"background: transparent; box-shadow: inset 0 0 0 1.5px {ROSE}; color: {ROSE}"
        if ghost
        else "background: #232323; color: #ffffff"
    )
    extra = ' aria-disabled="true"' if dim else ""
    return (
        f'<a href="{href}"{extra} style="flex: none; min-height: 54px; display: flex; align-items: center; '
        "justify-content: center; border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600; "
        f'{look}{"; opacity: .4" if dim else ""}">{text}</a>'
    )


def consent(with_photo=True):
    """M10⁰ на каркасе приложения (владелец 23.10): шапка `Screen` «‹ заголовок», над кнопками — что
    получится (её фото и пример без фото, с подписями), кнопки `Button`: основная «С моим фото» и обводка
    «Без фото». Без своего фото основная бледная и ведёт добавить фото, левая плитка — «Добавить фото»."""
    if with_photo:
        left = (
            f'<img src="{HER}" alt="Твоё фото" style="width: 100%; height: 100%; object-fit: cover; '
            'object-position: 50% 15%"><a href="Fit.dc.html" style="position: absolute; left: 8px; bottom: 8px; '
            "height: 30px; padding: 0 12px; display: flex; align-items: center; border-radius: 15px; "
            f'background: rgba(253,247,249,.92); font-size: 13px; font-weight: 600; color: {ROSE}; '
            'text-decoration: none">Заменить</a>'
        )
        frame_l = "background: #ece0e5"
    else:
        left = (
            '<a href="Fit.dc.html" style="height: 100%; display: flex; flex-direction: column; align-items: center; '
            'justify-content: center; gap: 4px; padding: 0 12px; text-align: center; text-decoration: none">'
            f'<svg width="28" height="28" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: {MUTED}; '
            'stroke-width: 1.8; stroke-linecap: round"><path d="M12 5v14M5 12h14"></path></svg>'
            f'<span style="font-size: 15px; font-weight: 600; color: {INK}">Добавить фото</span>'
            f'<span style="font-size: 13px; line-height: 17px; color: {MUTED}">Во весь рост, где ты одна</span></a>'
        )
        frame_l = f"outline: 1.5px dashed {DIM}; outline-offset: -1.5px"

    def col(frame_html, frame_style, caption):
        return (
            '<div style="flex: 1; display: flex; flex-direction: column; gap: 6px">'
            f'<div style="position: relative; flex: 1; border-radius: 16px; overflow: hidden; {frame_style}">'
            f"{frame_html}</div>"
            f'<span style="text-align: center; font-size: 13px; line-height: 18px; color: {MUTED}">{caption}</span></div>'
        )

    right = '<img src="mood/collage-example.jpg" alt="Пример коллажа без фото" style="width: 100%; height: 100%; object-fit: cover">'
    body = (
        navbar("Нарисовать с тобой?", "MoodColors.dc.html")
        + f'<p style="margin: 0; font-size: 15px; line-height: 21px; color: {MUTED}; text-wrap: pretty">С твоим фото '
        "на коллаже будешь ты. Без него нарисую девушку в твоём стиле.</p>"
        + '<div style="flex: 1; min-height: 0; margin-top: 18px; display: flex; gap: 12px">'
        + col(left, frame_l, "Твоё фото")
        + col(right, "background: #ece0e5", "Пример без фото")
        + "</div>"
        + '<div style="margin-top: 20px; display: flex; flex-direction: column; gap: 10px">'
        + app_btn("С моим фото", "MoodBuild.dc.html" if with_photo else "Fit.dc.html", dim=not with_photo)
        + app_btn("Без фото", "MoodBuild.dc.html", ghost=True)
        + "</div>"
        + f'<p style="margin: 12px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: {MUTED}">'
        "Передумаешь, поменяешь в профиле.</p>"
    )
    title = "Мудборд: нарисовать с тобой?" if with_photo else "Мудборд: нарисовать с тобой, фото нет"
    return page(title, body)


# ── M10 «Рисую»: рецепт и кадр в её палитре ──────────────────────────────────────────────────


def recipe(arriving_last=True, with_photo=True):
    """Из чего рисую: животное, растение, место, палитра и её фото последним; слова строкой под ними."""

    def img(src, pos="50% 40%", frame=False, arriving=False):
        ring = f"box-shadow: 0 0 0 2px {INK}; " if frame else ""
        move = (
            "opacity: .55; transform: translateY(-6px) scale(1.06); box-shadow: 0 10px 22px -10px rgba(44,42,38,.5); "
            if arriving
            else ""
        )
        return (
            f'<span style="flex: none; width: 56px; height: 72px; border-radius: 12px; overflow: hidden; '
            f'background: #ece0e5; {ring}{move}"><img src="{src}" alt="" style="width: 100%; height: 100%; '
            f'object-fit: cover; object-position: {pos}"></span>'
        )

    dots = "".join(f'<span style="width: 12px; height: 12px; border-radius: 6px; background: {c}"></span>' for c in PALETTE)
    pal = (
        '<span style="flex: none; width: 56px; height: 72px; box-sizing: border-box; border-radius: 12px; '
        f"background: {SURF}; border: 1px solid {LINE}; display: grid; grid-template-columns: 12px 12px; gap: 8px; "
        f'align-content: center; justify-content: center">{dots}</span>'
    )
    cards = (
        img("mood/animal-pantera.jpg", "50% 30%")
        + img("mood/plant-camellia.jpg", "50% 50%")
        + img("mood/space-city.jpg", "50% 40%")
        + pal
        + (img(HER, "50% 18%", frame=True, arriving=arriving_last) if with_photo else "")
    )
    return (
        f'<div aria-label="Из чего рисую" style="display: flex; gap: 8px; margin-top: 16px">{cards}</div>'
        f'<p style="margin: 8px 0 0; font-size: 13px; line-height: 18px; font-weight: 600; color: {INK}">{WORDS}</p>'
    )


def frame(step="Рисую", blur=24, height=432):
    blobs = [
        (-60, -40, 260, PALETTE[0]),
        (150, -30, 220, PALETTE[1]),
        (40, 120, 180, PALETTE[3]),
        (170, 170, 200, PALETTE[2]),
        (-40, 260, 220, PALETTE[5]),
        (140, 300, 220, PALETTE[4]),
        (70, 390, 160, PALETTE[1]),
    ]
    spans = "".join(
        f'<span style="position: absolute; left: {x}px; top: {y}px; width: {d}px; height: {d * 1.25:.0f}px; '
        f'border-radius: 50%; background: {c}; opacity: .9; filter: blur({blur}px)"></span>'
        for x, y, d, c in blobs
    )
    grain = (
        f'<svg width="288" height="{height}" aria-hidden="true" style="position: absolute; inset: 0; opacity: .22; '
        'mix-blend-mode: multiply"><filter id="g"><feTurbulence type="fractalNoise" baseFrequency=".85" numOctaves="2" '
        'stitchTiles="stitch"></feTurbulence><feColorMatrix type="saturate" values="0"></feColorMatrix></filter>'
        f'<rect width="288" height="{height}" filter="url(#g)"></rect></svg>'
    )
    pill = "" if not step else (
        '<span style="position: absolute; left: 12px; bottom: 12px; height: 32px; padding: 0 12px; border-radius: 16px; '
        "background: rgba(253,247,249,.9); display: flex; align-items: center; gap: 8px; font-size: 14px; "
        f'font-weight: 600; color: {INK}"><span class="ob-pulse" aria-hidden="true" style="width: 8px; height: 8px; '
        f'border-radius: 4px; background: #a8425f"></span>{step}</span>'
    )
    return (
        '<div role="img" aria-label="Коллаж рисуется" style="position: relative; flex: none; align-self: center; '
        f"margin-top: 14px; width: 288px; height: {height}px; border-radius: 20px; overflow: hidden; background: #E3DBD3; "
        f'box-shadow: inset 0 0 0 1px {LINE}">{spans}{grain}{pill}</div>'
    )


def build(long=False):
    text = (
        "Дольше обычного. Коллаж дождётся тебя, пришлю пуш."
        if long
        else "Минута. Можно уйти, пришлю, когда будет готов."
    )
    body = (
        topbar(right="Потом", href="Prisms.dc.html")
        + h1("Рисую твой мудборд")
        + lead(text)
        + recipe(arriving_last=not long)
        + frame("Рисую", 16 if long else 24)
    )
    if long:
        body += f'<div style="margin-top: auto; padding-top: 12px">{btn_line("Закрыть, пришли пуш", "Prisms.dc.html", top=0)}</div>'
    return page("Мудборд: дольше обычного" if long else "Мудборд: рисую", body)


def failed(cap=False):
    title, text, act, href = (
        (
            "Сборка сейчас недоступна",
            "Попробуй через пару часов. Ответы сохранены.",
            "Закрыть",
            "StyleDone.dc.html",
        )
        if cap
        else ("Не собрался", "Ответы сохранены, ничего заново отвечать не нужно.", "Повторить", "MoodBuild.dc.html")
    )
    card = (
        f'<div style="margin-top: 14px; padding: 14px 16px; border-radius: 16px; background: {SURF}; '
        f'border: 1px solid {LINE}"><b style="display: block; font-size: 16px; line-height: 21px">{title}</b>'
        f'<span style="display: block; margin-top: 4px; font-size: 14px; line-height: 20px; color: {MUTED}">{text}'
        "</span></div>"
    )
    act_html = (
        btn_line(act, href, top=0, height=56, strong=True) if cap else btn_fill(act, href, top=0)
    )
    body = (
        topbar(right="Потом", href="Prisms.dc.html")
        + h1("Рисую твой мудборд")
        + recipe(arriving_last=False)
        + frame_still()
        + card
        + f'<div style="margin-top: auto; padding-top: 12px">{act_html}</div>'
    )
    return page("Мудборд: сборка на паузе" if cap else "Мудборд: не собрался", body)


def frame_still():
    """Кадр без шага: сборка встала, палитра остаётся размытой."""
    return frame("", 30, 360)


# ── M9, 10в: текст ───────────────────────────────────────────────────────────────────────────


def phrase():
    s = rd("MoodPhrase.dc.html")
    s = s.replace(
        "Центр коллажа. Можно голосом, можно текстом.", "Нейросеть добавит это в коллаж."
    )
    s = s.replace(
        "Одна ассоциация, которая точно твоя. Без личного: Нить и коллаж видят только слова про стиль.",
        "Одна ассоциация, которая точно твоя, до 60 знаков. Без личного: Нить и коллаж видят только слова про стиль.",
    )
    if "0 / 60" not in s:
        s = s.replace(
            '<p style="margin: 10px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">',
            f'<span style="align-self: flex-end; margin-top: 4px; font-size: 12px; line-height: 16px; color: {MUTED}">'
            '0 / 60</span><p style="margin: 6px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">',
            1,
        )
    if "Осталось 2 пересборки" not in s:
        s = s.replace(
            '<div style="margin-top: auto; padding-top: 12px">',
            '<div style="margin-top: auto; padding-top: 12px"><p style="margin: 0 0 8px; text-align: center; '
            f'font-size: 13px; line-height: 18px; color: {MUTED}">Осталось 2 пересборки</p>',
            1,
        )
    return s


def style_building():
    s = rd("StyleBuilding.dc.html")
    s = s.replace(
        "Собираю мудборд: 5 из 8 плиток. Пришлю, когда будет готов.",
        "Рисую твой мудборд. Пришлю, когда будет готов.",
    )
    s = s.replace(">Смотреть сборку<", ">Смотреть<")
    bar = re.search(
        r'<span style="margin-top: 10px; display: flex; width: 190px; height: 4px;[^>]*><span class="ob-pulse"[^>]*></span></span>',
        s,
    )
    if bar:
        s = s.replace(bar.group(0), "")
    return s


# ── шеринг ───────────────────────────────────────────────────────────────────────────────────


def share(face=False):
    note = (
        f'<p style="margin: 14px 8px 0; text-align: center; font-size: 15px; line-height: 21px; font-weight: 600; '
        f'color: {INK}; text-wrap: balance">На коллаже ты. После публикации его не отозвать.</p>'
        if face
        else f'<p style="margin: 14px 8px 0; text-align: center; font-size: 14px; line-height: 20px; color: {MUTED}; '
        'text-wrap: balance">Без имени, номера и даты: слова, коллаж и знак SWAP.</p>'
    )
    preview = (
        '<div style="margin-top: 16px; align-self: center; width: 252px; height: 448px; border-radius: 16px; '
        'overflow: hidden; box-shadow: 0 24px 50px -22px rgba(44,42,38,.55), 0 0 0 1px rgba(44,42,38,.06)">'
        '<img src="mood/share-mood.jpg" alt="Картинка для сторис: коллаж, три слова, палитра, SWAP" '
        'style="width: 100%; height: 100%; object-fit: cover"></div>'
    )
    body = (
        navbar("Поделиться мудбордом", "MoodResult.dc.html")
        + preview
        + note
        + f'<div style="margin-top: auto; padding-top: 12px">{btn_fill("Поделиться", "MoodResult.dc.html", SHARE_ICON, top=0)}</div>'
    )
    return page("Мудборд: поделиться, на коллаже ты" if face else "Мудборд: поделиться", body)


def stars_share():
    s = rd("StarsShare.dc.html")
    if "mood/share-stars.jpg" in s:
        return stars_header(s)
    s = s.replace(
        "Картинка без твоих данных: знак, вкус, палитра и вещи.", "Без имени, номера и даты рождения."
    )
    i = s.index('<div style="position: relative; margin-top: 14px; width: 262px;')
    depth, j = 0, i
    for m in re.finditer(r"<div\b|</div>", s[i:]):
        depth += 1 if m.group(0) == "<div" else -1
        if depth == 0:
            j = i + m.end()
            break
    preview = (
        '<div style="position: relative; margin-top: 16px; width: 252px; height: 448px; align-self: center; '
        "border-radius: 16px; overflow: hidden; box-shadow: 0 24px 50px -20px rgba(0,0,0,.6), "
        '0 0 0 1px rgba(244,234,235,.08)"><img src="mood/share-stars.jpg" alt="Картинка для сторис: знак, вкус, '
        'палитра, SWAP" style="width: 100%; height: 100%; object-fit: cover"></div>'
    )
    return stars_header(s[:i] + preview + s[j:])


def stars_header(s):
    """Шапка «‹ заголовок» одной строкой, как у `Screen`, ночным цветом; «Закрыть» снято (владелец 23.10)."""
    if "margin-left: -4px; color: #F4EAEB" in s:
        return s
    a = s.index('<div style="position: relative; display: flex; align-items: center; justify-content: space-between; '
                'margin-top: 4px; min-height: 44px">')
    b = s.index("Поделиться картой знака</h1>", a) + len("Поделиться картой знака</h1>")
    return s[:a] + navbar("Поделиться картой знака", "StarsCard.dc.html", color="#F4EAEB") + s[b:]


# ── сборка ───────────────────────────────────────────────────────────────────────────────────

BOTTOM_OFFSET = 662
STALE = (
    f'<div style="margin: 4px 0 6px; min-height: 48px; display: flex; align-items: center; justify-content: space-between; '
    f'gap: 10px; padding: 0 6px 0 14px; border-radius: 14px; background: {SURF}; border: 1px solid {LINE}">'
    '<span style="font-size: 14px; line-height: 19px">Ответы поменялись. Нарисовать заново?</span>'
    f'<a href="MoodBuild.dc.html" style="flex: none; min-height: 44px; padding: 0 8px; display: flex; align-items: center; '
    f'font-size: 14px; font-weight: 600; color: {ROSE}; text-decoration: none">Нарисовать</a></div>'
)

def words_sheet():
    """M11б: шторка замены слова та же, подложка — новый M11 (без «Своё фото»)."""
    s = rd("MoodWordsSheet.dc.html")
    i = s.index('<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20;')
    j = s.index("</section>", i) + len("</section>")
    return page("Мудборд: заменить слово", result(), s[i:j])


OUT = {
    "MoodConsent.dc.html": consent(True),
    "MoodConsentNoPhoto.dc.html": consent(False),
    "MoodBuild.dc.html": build(False),
    "MoodBuildLong.dc.html": build(True),
    "MoodError.dc.html": failed(False),
    "MoodErrorCap.dc.html": failed(True),
    "MoodResult.dc.html": page("Мудборд: результат", result()),
    "MoodResultBottom.dc.html": page("Мудборд: результат, внизу", result(BOTTOM_OFFSET)),
    "MoodResultZero.dc.html": page("Мудборд: пересборки закончились", result(BOTTOM_OFFSET + 26, zero=True)),
    "MoodResultStale.dc.html": page(
        "Мудборд: ответы поменялись",
        result(top_extra=STALE, note="Нарисовала без твоего фото: на снимке не только ты."),
    ),
    "MoodMeh.dc.html": page("Мудборд: не очень", result(), meh_sheet()),
    "MoodReport.dc.html": page("Мудборд: жалоба", result(), report_sheet()),
    "MoodReportSent.dc.html": page("Мудборд: жалоба отправлена", result(), report_sent_sheet()),
    "MoodShare.dc.html": share(False),
    "MoodShareFace.dc.html": share(True),
    "StarsShare.dc.html": stars_share(),
    "MoodPhrase.dc.html": phrase(),
    "MoodWordsSheet.dc.html": words_sheet(),
    "StyleBuilding.dc.html": style_building(),
}
for name, html in OUT.items():
    wr(name, html)

# Ни один артборд больше не ведёт на снятый `MoodPhoto`.
for f in os.listdir(root):
    if f.endswith(".dc.html") and f != "MoodPhoto.dc.html":
        s = rd(f)
        if "MoodPhoto.dc.html" in s:
            wr(f, s.replace("MoodPhoto.dc.html", "MoodResult.dc.html"))

TITLES = {
    "MoodBuild.dc.html": "M10 · Рисую",
    "MoodBuildLong.dc.html": "M10′ · Дольше обычного",
    "MoodResult.dc.html": "M11 · Результат",
    "MoodResultBottom.dc.html": "M11‴ · Действия и «Уточнить»",
    "MoodError.dc.html": "M12 · Не собрался",
    "MoodShare.dc.html": "M11г · Поделиться",
    "StyleBuilding.dc.html": "10в · Рисую",
}
NEW = {
    "MoodResultZero.dc.html": ("M11 · Пересборки закончились", 4500, 37884),  # место снятого `MoodPhoto`
    "MoodShareFace.dc.html": ("M11г′ · Поделиться: на коллаже ты", 4500, 40292),
    "MoodErrorCap.dc.html": ("M12″ · Сборка на паузе", 1500, 41496),
    "MoodConsent.dc.html": ("M10⁰ · Нарисовать с тобой?", 2250, 41496),
    "MoodConsentNoPhoto.dc.html": ("M10⁰′ · Своего фото нет", 3000, 41496),
    "MoodResultStale.dc.html": ("M11′ · Ответы поменялись, фото не ушло", 3750, 41496),
    "MoodReport.dc.html": ("M11д · Жалоба на коллаж", 4500, 41496),
    "MoodReportSent.dc.html": ("M11д′ · Жалоба: спасибо", 5250, 41496),
}
canvas_path = os.path.join(root, "canvas.json")
canvas = json.load(open(canvas_path, encoding="utf-8"))
canvas["boards"].pop("MoodPhoto.dc.html", None)
canvas["order"] = [k for k in canvas["order"] if k != "MoodPhoto.dc.html"]
for name, title in TITLES.items():
    canvas["boards"][name]["title"] = title
for name, (title, x, y) in NEW.items():
    taken = [
        k
        for k, b in canvas["boards"].items()
        if k != name
        and not k.startswith("Flow")
        and x < b["x"] + b["w"]
        and b["x"] < x + 390
        and y < b["y"] + b["h"]
        and b["y"] < y + 844
    ]
    frames = [
        k
        for k, b in canvas["boards"].items()
        if k.startswith("Flow")
        and b["x"] <= x
        and x + 390 <= b["x"] + b["w"]
        and b["y"] <= y
        and y + 844 <= b["y"] + b["h"]
    ]
    assert frames, f"{name}: вне рамки раздела"
    assert not taken, f"{name}: место занято {taken}"
    canvas["boards"][name] = {"h": 844, "is_interactive": True, "title": title, "w": 390, "x": x, "y": y}
    if name not in canvas["order"]:
        canvas["order"].append(name)
json.dump(canvas, open(canvas_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
if os.path.exists(os.path.join(root, "MoodPhoto.dc.html")):
    os.remove(os.path.join(root, "MoodPhoto.dc.html"))
print("ok")
