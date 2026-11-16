"""Макеты шага 6 фазы 2 (SPEC-2): мягкий экран исчерпания с двумя выходами.

Запуск: python3 build_mockups4.py. Пишет Soft*.dc.html в исходники холста и ставит их в ряд «Фаза 2»
после Д12. Существующие артборды не меняет: шторка ложится поверх копии экрана, где кончилось.
"""

import json
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[1] / "new-accent-2026-10-13/canvas-src/swapnew/project"

INK, MUTED, ACCENT, LINE = "#272128", "#6b5e64", "#9b3a57", "#e6d6dc"
DIM = '<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.6)"></div>'
BTN = (
    "height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; "
    "border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600"
)
WAIT = f'<a href="#" style="{BTN}; background: #232323; color: #ffffff">Хорошо</a>'


def open_now(price: str | None) -> str:
    tail = f'<span style="font-weight: 500; color: {MUTED}">&nbsp;· {price}</span>' if price else ""
    return (
        f'<a href="#" style="{BTN}; margin-top: 8px; background: transparent; color: {INK}; '
        f'box-shadow: inset 0 0 0 1.5px {LINE}; gap: 0">Открыть сейчас{tail}</a>'
    )


def sheet(label: str, head: str, sub: str, extra: str, price: str | None, note: str = "") -> str:
    note_html = (
        f'<p style="margin: 10px 0 0; font-size: 13px; line-height: 18px; color: {MUTED}; text-align: center">{note}</p>'
        if note
        else ""
    )
    return (
        DIM
        + f'<section role="dialog" aria-label="{label}" style="position: absolute; left: 0; right: 0; bottom: 0; '
        "z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; color: #272128; "
        'border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 18px; '
        'border-radius: 2px; background: #d8c9cf"></span>'
        f'<b style="font-size: 22px; line-height: 28px; text-wrap: balance">{head}</b>'
        f'<p style="margin: 6px 0 0; font-size: 15px; line-height: 21px; color: {MUTED}">{sub}</p>'
        f"{extra}"
        f'<div style="margin-top: 20px">{WAIT}{open_now(price)}</div>'
        f"{note_html}"
        "</section>"
    )


def overlay(base: str, add: str, title: str) -> str:
    s = (SRC / base).read_text()
    end = s.rindex("</div>\n</x-dc>")
    s = s[:end] + add + s[end:]
    i, j = s.index("<title>"), s.index("</title>")
    return s[:i] + f"<title>{title}" + s[j:]


TAKE_ITEM = (
    f'<a href="#" style="align-self: flex-start; min-height: 44px; display: flex; align-items: center; gap: 4px; '
    f'margin-top: 4px; font-size: 15px; font-weight: 600; color: {ACCENT}; text-decoration: none">Снять вещь ›</a>'
)

OUT = {
    "SoftTryonOut.dc.html": (
        "Д13 · Примерки вернутся: два выхода",
        overlay(
            "Feed.dc.html",
            sheet(
                "Примерки снова будут 3 декабря",
                "Примерки снова будут 3&nbsp;декабря",
                "Сохрани платье сердцем, чтобы примерить его тогда.",
                "",
                "от 49 ₽",
            ),
            "Примерки вернутся 3 декабря",
        ),
    ),
    "SoftLookOut.dc.html": (
        "Д14 · Образ на тебе вернётся: два выхода и вещь",
        overlay(
            "NitOnMe.dc.html",
            sheet(
                "Следующий образ на тебе в понедельник",
                "Следующий образ на тебе в&nbsp;понедельник",
                "А раньше, если снимешь свою вещь: примерю образ с ней уже на этой неделе.",
                TAKE_ITEM,
                "от 399 ₽",
            ),
            "Образ на тебе вернётся в понедельник",
        ),
    ),
    "SoftTryonOutIos.dc.html": (
        "Д15 · То же на iPhone: без цены",
        overlay(
            "Feed.dc.html",
            sheet(
                "Примерки снова будут 3 декабря",
                "Примерки снова будут 3&nbsp;декабря",
                "Сохрани платье сердцем, чтобы примерить его тогда.",
                "",
                None,
                "Откроется Telegram",
            ),
            "Примерки вернутся 3 декабря, iPhone",
        ),
    ),
}
for name, (_t, html) in OUT.items():
    (SRC / name).write_text(html)

canvas_path = SRC / "canvas.json"
canvas = json.loads(canvas_path.read_text())
y = canvas["boards"]["FreeTodayFlat.dc.html"]["y"]
x0 = canvas["boards"]["NitOnMeDone.dc.html"]["x"]
for n, name in enumerate(OUT):
    canvas["boards"][name] = {"x": x0 + (n + 1) * 470, "y": y, "w": 390, "h": 844, "title": OUT[name][0]}
    if name not in canvas["order"]:
        canvas["order"].append(name)
canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
print("ok", list(OUT))
