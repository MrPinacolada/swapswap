"""Волна 4, 22.10: дорисовки Нити до кода (`18-wave4-spec.md`, «Ход сборки» → «Осталось» п. 1; бриф impeccable
подтверждён владельцем 22.10). Правим только названные артборды, новые — рядом с соседями.

Правки на месте:
- `StylistMeh` — пятая причина «Много вещей из магазинов»; причины переносятся во второй ряд, а не уходят за край;
- `StylistAnswer` — чип «Только из моего» последним (он виден всегда, когда в образах есть магазин);
- `StylistPhoto` — вещь с фото вопроса в каждом образе: миниатюра кадра в свободном углу раскладки;
- `StyleDone`, `StyleDoneBottom`, `StyleProgress` — у «Нить» на карточке-розе нет линии (решение 21.10);
- `StarsCardNoMatch` — строка «Покажу, что в твоих вещах ближе всего» под текстом Z2б;
- `StyleExplain` — строки «Из разговоров с Нитью» и «Что замечаю сама».

Новые:
- `StylistReport` (12м″) — шторка «Что не так с ответом?», выбрано «Другое» с полем;
- `StylistReportThanks` (12м‴) — «Спасибо, разберём» и отметка «Ты пожаловалась» на пузыре;
- `StylistLimit` (12п) — реплика лимита и быстрые вопросы;
- `StyleNitUnread` (10а′) — карточка-роза с непрочитанным ответом (поверх `StyleDoneBottom`: роза ниже сгиба);
- `StyleExplainMore` (10г″) — шторка «Что замечаю сама».

Тексты «Про Нить» («Вещи из магазинов показываю только как недостающие…») и сноска «Переписку… не учитываю»
не трогаем до юр-правки в конце (владелец 22.10), хотя после 21.10 они говорят не то, что Нить делает.

Запуск из `canvas-src/`: `python3 tools/build_wave4_states.py swapnew`. Идемпотентен.
"""

import json
import os
import re
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")
INK, MUTED, LINE, SURF, PAPER, ROSE = "#272128", "#6b5e64", "#e6d6dc", "#fdf7f9", "#f4ebef", "#9b3a57"
CHIP = (
    "flex: none; height: 40px; padding: 0 14px; border: 1px solid #e6d6dc; border-radius: 13px; "
    "background: #fdf7f9; color: #272128; font: inherit; font-size: 14px; font-weight: 600; white-space: nowrap"
)
CHEV = (
    '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    'stroke: {c}; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg>'
)


def rd(name):
    return open(os.path.join(root, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


def sub1(s, old, new, name):
    """Ровно одна замена — иначе артборд не тот, что ожидаем."""
    n = s.count(old)
    assert n == 1, f"{name}: ожидали 1 вхождение, нашли {n}: {old[:60]}"
    return s.replace(old, new)


def retitle(s, title):
    return re.sub(r"<title>.*?</title>", f"<title>{title}</title>", s, count=1)


def overlay(s, html):
    """Затемнение и шторка поверх экрана: внутрь корневого блока артборда, последними."""
    end = s.index("</x-dc>")
    j = s.rindex("</div>", 0, end)
    return s[:j] + html + s[j:]


def sheet(label, body):
    return (
        # Свой слой: у раскладок образов картинки с `z-index`, без слоя они ложились поверх шторки.
        '<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; '
        'background: rgba(20,17,19,.5)"></div>'
        f'<section role="dialog" aria-label="{label}" style="position: absolute; left: 0; right: 0; bottom: 0; '
        "z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; "
        'flex-direction: column"><span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; '
        f'margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>{body}</section>'
    )


# ── 12б′ пятая причина ───────────────────────────────────────────────────────────────────────


def meh():
    s = rd("StylistMeh.dc.html")
    if "Много вещей из магазинов" in s:
        return s
    s = sub1(
        s,
        '<div role="group" aria-label="Быстрые вопросы" style="flex: none; display: flex; gap: 8px; '
        'padding: 8px 0 0 16px; overflow: hidden; ">',
        '<div role="group" aria-label="Что не так с образом" style="flex: none; display: flex; flex-wrap: wrap; '
        'gap: 8px; padding: 8px 12px 0">',
        "StylistMeh",
    )
    bold = f'<button type="button" style="{CHIP}">Слишком смело</button>'
    # Три ряда вместо четырёх: новая причина в паре со «Слишком смело», «Другой вариант» — последним;
    # у чипов причин поля по 12 px — иначе пара не влезает в строку.
    s = sub1(
        s,
        bold,
        bold + f'<button type="button" style="{CHIP}">Много вещей из магазинов</button>',
        "StylistMeh",
    )
    i = s.index('aria-label="Что не так с образом"')
    j = s.index("</div>", i)
    return s[:i] + s[i:j].replace("padding: 0 14px", "padding: 0 12px") + s[j:]


# ── 12б чип «Только из моего» ────────────────────────────────────────────────────────────────


def answer_own_only():
    s = rd("StylistAnswer.dc.html")
    if ">Только из моего<" in s:
        return s
    return sub1(
        s,
        f'<button type="button" style="{CHIP}">Что накинуть сверху</button>',
        f'<button type="button" style="{CHIP}">Только из моего</button>',
        "StylistAnswer",
    )


# ── 12в вещь с фото в образе ─────────────────────────────────────────────────────────────────


def photo_tile():
    s = rd("StylistPhoto.dc.html")
    if 'aria-label="Вещь с твоего фото"' in s:
        return s
    thumb = (
        '<img src="img/sm-vest.jpg" alt="" aria-label="Вещь с твоего фото" style="position: absolute; left: 10px; '
        "top: 134px; width: 50px; height: 62px; object-fit: cover; object-position: 50% 22%; border-radius: 10px; "
        'box-shadow: 0 0 0 2px #fdf7f9, 0 4px 8px rgba(44,42,38,.18); z-index: 5"></span>'
    )
    marker = 'aria-label="Образ раскладкой"'
    parts = s.split(marker)
    assert len(parts) == 3, f"StylistPhoto: ожидали два образа, нашли {len(parts) - 1}"
    out = [parts[0]]
    for chunk in parts[1:]:
        k = chunk.index("</span>")
        out.append(chunk[:k] + thumb + chunk[k + len("</span>") :])
    return marker.join(out)


# ── карточка-роза: без линии, непрочитанный ответ ────────────────────────────────────────────

LINE_AFTER_TITLE = '<span style="width: 72px; height: 1px; background: rgba(253,247,249,.55)"></span>'


def no_line(name):
    s = rd(name)
    return s.replace(LINE_AFTER_TITLE, "")


def nit_unread():
    s = no_line("StyleDoneBottom.dc.html")
    s = retitle(s, "Стиль: новый ответ Нити")
    s = sub1(
        s,
        "line-height: 26px\">Нить</b>",
        "line-height: 26px\">Нить</b><span role=\"img\" aria-label=\"Новый ответ\" style=\"width: 10px; "
        'height: 10px; border-radius: 5px; background: #f5c6a6; box-shadow: 0 0 0 3px rgba(245,198,166,.25)"></span>',
        "StyleNitUnread",
    )
    s = sub1(
        s,
        "«Помню платье с пальто к выставке. На день рождения можно смелее: то же платье, но с сумкой.»",
        "«На свидание: чёрное платье и кожаная куртка. К ним не хватает небольшой сумки.»",
        "StyleNitUnread",
    )
    s = sub1(s, ">Сегодня, 11:20<", ">Только что<", "StyleNitUnread")
    return s


# ── Z2б «ближе всего» ────────────────────────────────────────────────────────────────────────


def stars_closest():
    s = rd("StarsCardNoMatch.dc.html")
    if "ближе всего, но не совсем" in s:
        return s
    para = "Это не про твой вкус, просто у знака свои любимые оттенки.</p>"
    row = (
        '<a href="ItemCard.dc.html" style="position: relative; display: flex; align-items: center; gap: 12px; '
        "margin-top: 10px; min-height: 64px; padding: 8px 12px; box-sizing: border-box; border-radius: 14px; "
        'background: #232240; text-decoration: none; color: #F4EAEB"><span style="flex: none; width: 40px; '
        "height: 48px; display: flex; align-items: center; justify-content: center; padding: 3px; box-sizing: "
        'border-box; border-radius: 8px; background: #2E2D4F"><img src="/_blob/2a043e6b49fab4b10f417e41ad4ea673" '
        'alt="Пальто с поясом" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
        '<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px">'
        'Покажу, что в твоих вещах ближе всего</b><span style="font-size: 13px; line-height: 17px; color: #B9AFB7">'
        "ближе всего, но не совсем</span></span>" + CHEV.format(c="#B9AFB7") + "</a>"
    )
    return sub1(s, para, para + row, "StarsCardNoMatch")


# ── 10г строки Нити и «Что замечаю сама» ─────────────────────────────────────────────────────


def explain_row(label, value, actions):
    acts = "".join(
        f'<a href="{href}" style="display: flex; align-items: center; min-height: 44px; padding: 0 2px; '
        f'font-size: 14px; font-weight: 600; color: {ROSE}; text-decoration: none; white-space: nowrap">{t}</a>'
        for t, href in actions
    )
    return (
        '<div style="display: flex; align-items: center; gap: 10px; min-height: 56px; padding: 7px 14px; '
        f'border-top: 1px solid {LINE};"><span style="flex: 1; min-width: 0; display: flex; flex-direction: column">'
        f'<span style="font-size: 15px; line-height: 20px; font-weight: 600">{label}</span>'
        f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">{value}</span></span>'
        f'<span style="flex: none; display: flex; gap: 12px">{acts}</span></div>'
    )


def explain():
    s = rd("StyleExplain.dc.html")
    if "Из разговоров с Нитью" in s:
        return s
    anchor = "Мини, принты. Стразы узнаю не всегда</span></span>"
    i = s.index(anchor)
    j = s.index("</div>", i) + len("</div>")
    rows = explain_row(
        "Из разговоров с Нитью",
        "не предлагаю: каблуки · люблю: зелёный",
        [("изменить", "Stylist.dc.html"), ("убрать", "StyleExplainSaved.dc.html")],
    ) + explain_row(
        "Что замечаю сама",
        "нравятся юбки, чёрное, кожа",
        [("подробнее", "StyleExplainMore.dc.html")],
    )
    return s[:j] + rows + s[j:]


def explain_more():
    s = retitle(explain(), "Стиль: что замечаю сама")
    rows = [
        ("Нравится в ленте", "юбка, чёрный, кожа, классика"),
        ("Пролистываешь в ленте", "спорт, неон"),
        ("Образ на сегодня", "платье + пальто: нравится"),
        ("Образы на полке", "пальто + джинсы + кроссовки"),
        ("Примерки", "платье + сумка"),
        ("Переходы в магазины", "сумка, ботинки"),
    ]
    items = "".join(
        f'<div style="display: flex; flex-direction: column; gap: 2px; padding: 10px 0; '
        f'{"border-top: 1px solid " + LINE + ";" if n else ""}"><span style="font-size: 13px; line-height: 17px; '
        f'font-weight: 600; color: {MUTED}">{t}</span><span style="font-size: 15px; line-height: 21px">{v}</span></div>'
        for n, (t, v) in enumerate(rows)
    )
    body = (
        '<b style="font-size: 20px; line-height: 26px">Что замечаю сама</b>'
        f'<p style="margin: 6px 0 4px; font-size: 14px; line-height: 20px; color: {MUTED}; text-wrap: pretty">'
        "Меняется само, когда ты листаешь ленту и отмечаешь образы. Это видит и Нить.</p>"
        f'<div style="display: flex; flex-direction: column">{items}</div>'
        '<a href="StyleExplain.dc.html" style="margin-top: 14px; height: 48px; display: flex; align-items: center; '
        "justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; "
        'text-decoration: none; font-size: 15px; font-weight: 600">Понятно</a>'
    )
    return overlay(s, sheet("Что замечаю сама", body))


# ── 12м″ жалоба и 12м‴ «Спасибо» ─────────────────────────────────────────────────────────────

REASONS = [
    "Про фигуру, вес или здоровье",
    "Обидно или грубо",
    "Неправда или не по вопросу",
    "Слишком навязывает покупки",
    "Другое",
]


def radio(on):
    if on:
        return (
            f'<span aria-hidden="true" style="flex: none; width: 22px; height: 22px; box-sizing: border-box; '
            f"border-radius: 11px; border: 7px solid {INK}; background: {SURF}\"></span>"
        )
    return (
        '<span aria-hidden="true" style="flex: none; width: 22px; height: 22px; box-sizing: border-box; '
        'border-radius: 11px; border: 1.5px solid #b9aab1"></span>'
    )


def report():
    s = retitle(rd("StylistAnswer.dc.html"), "Нить: жалоба на ответ")
    rows = "".join(
        f'<div role="radio" aria-checked="{"true" if r == "Другое" else "false"}" style="display: flex; '
        f"align-items: center; gap: 12px; min-height: 52px; {'border-top: 1px solid ' + LINE + ';' if n else ''} "
        f'font-size: 16px; line-height: 21px">{radio(r == "Другое")}{r}</div>'
        for n, r in enumerate(REASONS)
    )
    field = (
        '<div style="margin-top: 4px; min-height: 84px; box-sizing: border-box; padding: 10px 14px; '
        f"background: {PAPER}; border: 1.5px solid {INK}; border-radius: 14px; font-size: 15px; line-height: 21px\">"
        "Предложила каблуки, хотя я писала, что не ношу</div>"
        f'<span style="align-self: flex-end; margin-top: 4px; font-size: 12px; line-height: 16px; color: {MUTED}">'
        "46 / 300</span>"
    )
    body = (
        '<b style="font-size: 20px; line-height: 26px">Что не так с ответом?</b>'
        f'<p style="margin: 6px 0 6px; font-size: 14px; line-height: 20px; color: {MUTED}; text-wrap: pretty">'
        "Отправлю нам вопрос и этот ответ, чтобы разобраться. Фото не отправляю.</p>"
        f'<div role="radiogroup" aria-label="Причина" style="display: flex; flex-direction: column">{rows}</div>'
        + field
        + '<a href="StylistReportThanks.dc.html" style="margin-top: 12px; height: 56px; display: flex; '
        "align-items: center; justify-content: center; border-radius: 14px; background: #232323; color: #ffffff; "
        'text-decoration: none; font-size: 16px; font-weight: 600">Отправить</a>'
    )
    return overlay(s, sheet("Что не так с ответом?", body))


def report_thanks():
    s = retitle(rd("StylistAnswer.dc.html"), "Нить: жалоба отправлена")
    bubble_end = "весь день на ногах.<span"
    i = s.index(bubble_end)
    j = s.index("</div>", i) + len("</div>")
    note = (
        f'<span style="align-self: flex-start; margin: 4px 0 0 6px; font-size: 12px; line-height: 16px; '
        f'color: {MUTED}">Ты пожаловалась</span>'
    )
    s = s[:j] + note + s[j:]
    body = (
        '<b style="font-size: 20px; line-height: 26px">Спасибо, разберём</b>'
        f'<p style="margin: 6px 0 0; font-size: 16px; line-height: 23px; text-wrap: pretty">'
        "Такие ответы помогают Нити стать точнее.</p>"
        '<a href="StylistAnswer.dc.html" style="margin-top: 20px; height: 48px; display: flex; align-items: center; '
        "justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; "
        'text-decoration: none; font-size: 15px; font-weight: 600">Готово</a>'
    )
    return overlay(s, sheet("Спасибо, разберём", body))


# ── 12п лимит ────────────────────────────────────────────────────────────────────────────────


def limit():
    s = retitle(rd("Stylist.dc.html"), "Нить: живые ответы закончились")
    s = sub1(
        s,
        "justify-content: center; padding: 12px 16px 4px\">",
        "justify-content: flex-end; padding: 12px 16px 4px\">",
        "StylistLimit",
    )
    i = s.index('<div style="display: flex; flex-direction: column; align-items: center; text-align: center;')
    j = s.index("</p></div>", i) + len("</p></div>")
    bubbles = (
        '<div style="align-self: flex-end; max-width: 82%; margin-top: 12px; box-sizing: border-box; '
        "padding: 9px 13px; background: #f3dde4; border-radius: 20px 20px 6px 20px; font-size: 15px; "
        'line-height: 21px">Что надеть на свидание в пятницу?<span style="display: block; margin-top: 2px; '
        f'text-align: right; font-size: 11px; line-height: 14px; color: {MUTED}">21:10</span></div>'
        '<div style="align-self: flex-start; max-width: 82%; margin-top: 12px; box-sizing: border-box; '
        f"padding: 9px 13px; background: {SURF}; border: 1px solid {LINE}; border-radius: 20px 20px 20px 6px; "
        'font-size: 15px; line-height: 21px">Живые ответы на этот период закончились. Быстрые вопросы работают.'
        f'<span style="display: block; margin-top: 2px; text-align: right; font-size: 11px; line-height: 14px; '
        f'color: {MUTED}">21:10</span></div>'
    )
    return s[:i] + bubbles + s[j:]


# ── сборка ───────────────────────────────────────────────────────────────────────────────────

wr("StylistMeh.dc.html", meh())
wr("StylistAnswer.dc.html", answer_own_only())
wr("StylistPhoto.dc.html", photo_tile())
wr("StyleNitUnread.dc.html", nit_unread())
wr("StyleDone.dc.html", no_line("StyleDone.dc.html"))
wr("StyleDoneBottom.dc.html", no_line("StyleDoneBottom.dc.html"))
wr("StyleProgress.dc.html", no_line("StyleProgress.dc.html"))
wr("StarsCardNoMatch.dc.html", stars_closest())
wr("StyleExplainMore.dc.html", explain_more())
wr("StyleExplain.dc.html", explain())
wr("StylistReport.dc.html", report())
wr("StylistReportThanks.dc.html", report_thanks())
wr("StylistLimit.dc.html", limit())

# «Плохой ответ» в меню долгого нажатия ведёт на шторку жалобы.
BAD_BTN = (
    '<button type="button" style="height: 40px; padding: 0 14px; border: 0; border-radius: 12px; '
    'background: #272128; color: #fdf7f9; font: inherit; font-size: 14px; font-weight: 600">Плохой ответ</button>'
)
bad = rd("StylistBadAnswer.dc.html")
if "StylistReport.dc.html" not in bad:
    bad = sub1(
        bad,
        BAD_BTN,
        '<a href="StylistReport.dc.html" style="height: 40px; padding: 0 14px; display: flex; align-items: center; '
        "border-radius: 12px; background: #272128; color: #fdf7f9; text-decoration: none; font-size: 14px; "
        'font-weight: 600">Плохой ответ</a>',
        "StylistBadAnswer",
    )
    wr("StylistBadAnswer.dc.html", bad)

NEW = {
    # Внутри рамок разделов (`FlowStylist`, `FlowStyle`): рядом с 12м′, под ним и в ряду «не из чего собрать».
    "StylistReport.dc.html": ("12м″ · Жалоба: что не так", 3000, 32468),
    "StylistReportThanks.dc.html": ("12м‴ · Жалоба: спасибо", 3000, 33672),
    "StylistLimit.dc.html": ("12п · Живые ответы закончились", 1500, 30060),
    "StyleNitUnread.dc.html": ("10а′ · Новый ответ Нити", 3750, 35476),
    "StyleExplainMore.dc.html": ("10г″ · Что замечаю сама", 4500, 35476),
}
canvas_path = os.path.join(root, "canvas.json")
canvas = json.load(open(canvas_path, encoding="utf-8"))
for name, (title, x, y) in NEW.items():
    taken = [
        k
        for k, b in canvas["boards"].items()
        if k != name
        and not k.startswith("Flow")  # рамки разделов — контейнеры, доски лежат внутри них
        and abs(b["x"] - x) < b["w"]
        and abs(b["y"] - y) < b["h"]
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
print("ok")
