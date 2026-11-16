"""Макеты шага 12 фазы 2 (SPEC-2): образ Нити «На мне» прямо в чате.

Запуск: python3 build_mockups3.py. Пишет Nit*.dc.html в исходники холста и добавляет их в
canvas.json рядом с рядом «Фаза 2». Существующие артборды не меняет.
"""

import json
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "new-accent-2026-10-13/canvas-src/swapnew/project"
base = (SRC / "StylistAnswer.dc.html").read_text()
hero = re.search(r'<img class="td-in" src="([^"]+)"', (SRC / "TodayWall.dc.html").read_text()).group(1)

TILE = '<span aria-label="Образ раскладкой" style="position: relative; display: block; width: 156px; height: 208px;'
N = base.count(TILE)
assert N >= 2
END = "</span></a>"

PILL = (
    '<{tag} {attr} style="position: absolute; left: 8px; bottom: 8px; z-index: 6; height: 36px; padding: 0 14px; '
    "border: 0; border-radius: 18px; background: {bg}; color: {fg}; font: inherit; font-size: 14px; "
    'font-weight: 600; display: flex; align-items: center; gap: 6px; white-space: nowrap">{text}</{tag}>'
)
ON_ME = PILL.format(tag="button", attr='type="button"', bg="#232323", fg="#ffffff", text="На мне")
WAIT = PILL.format(
    tag="span", attr='role="status"', bg="rgba(39,33,40,.72)", fg="#ffffff",
    text='<span class="ob-pulse" style="width: 8px; height: 8px; border-radius: 4px; background: #f3dde4"></span>Примеряю',
)
DONE = PILL.format(tag="span", attr="", bg="rgba(253,247,249,.92)", fg="#272128", text="На тебе")


def tiles(s: str) -> list[tuple[int, int]]:
    out, pos = [], 0
    for _ in range(N):
        a = s.index(TILE, pos)
        b = s.index(END, a)
        out.append((a, b))
        pos = b
    return out


def with_first(s: str, inner_extra: str, *, photo: bool = False, dim: bool = False, second: str = ON_ME) -> str:
    spans = tiles(s)
    a1, b1 = spans[0]
    # сначала дальние плитки, чтобы индексы первой не поехали
    for _a, b in reversed(spans[1:]):
        s = s[:b] + second + s[b:]
    first = s[a1:b1]
    if photo:
        head = first[: first.index(">") + 1]
        first = head + f'<img src="{hero}" alt="Образ на тебе" style="position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; object-position: 50% 18%">'
    elif dim:
        first = first.replace("background: #fdf7f9", "background: #f4ebef", 1)
        first = first.replace('<img ', '<img data-dim ', 99).replace("filter: drop-shadow(0 4px 6px rgba(44,42,38,.16))", "opacity: .45")
    return s[:a1] + first + inner_extra + s[b1:]


def title(s: str, t: str) -> str:
    i, j = s.index("<title>"), s.index("</title>")
    return s[:i] + f"<title>{t}" + s[j:]


OUT = {
    "NitOnMe.dc.html": ("Д10 · Нить: «На мне» на плитке образа", title(with_first(base, ON_ME), "Нить: образ можно примерить на себе")),
    "NitOnMeWait.dc.html": ("Д11 · Нить: примеряю", title(with_first(base, WAIT, dim=True), "Нить: образ примеряется")),
    "NitOnMeDone.dc.html": ("Д12 · Нить: образ на тебе", title(with_first(base, DONE, photo=True), "Нить: образ на тебе")),
}
for name, (_t, html) in OUT.items():
    (SRC / name).write_text(html)

canvas_path = SRC / "canvas.json"
canvas = json.loads(canvas_path.read_text())
y = canvas["boards"]["FreeTodayFlat.dc.html"]["y"]
for n, name in enumerate(OUT):
    canvas["boards"][name] = {"x": (n + 2) * 470 + 200, "y": y, "w": 390, "h": 844, "title": OUT[name][0]}
    if name not in canvas["order"]:
        canvas["order"].append(name)
canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
print("ok", list(OUT))
