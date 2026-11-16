"""Макеты шага 5 фазы 2 (SPEC-2): «Сегодня» у бесплатной в день без нового образа на фото.

Запуск: python3 build_mockups2.py. Пишет Free*.dc.html в исходники холста и добавляет их в
canvas.json отдельным рядом. Существующие артборды не меняет.
"""

import json
import pathlib
import shutil

SRC = pathlib.Path(__file__).resolve().parents[1] / "new-accent-2026-10-13/canvas-src/swapnew/project"


def load(name: str) -> str:
    return (SRC / name).read_text()


def cut(s: str, start: str, end: str, new: str) -> str:
    i = s.index(start)
    j = s.index(end, i)
    return s[:i] + new + s[j:]


def title(s: str, t: str) -> str:
    return cut(s, "<title>", "</title>", f"<title>{t}")


# Стеклянная строка — та же, что «Утренний образ пушем?» и «Basic до 12 ноября» (TodayPushRow).
push = load("TodayPushRow.dc.html")
i = push.index('<div style="position: absolute; left: 24px; right: 24px; top: 112px; z-index: 3;')
j = push.index("</div>", push.index("Больше не предлагать", i)) + len("</div>")
ROW = push[i:j]
assert ROW.count("Утренний образ пушем?") == 1 and ROW.count("Включить") == 1
ROW = (
    # Владелец 16.11: длинный текст не влезал в строку — короче, в одну линию; кнопка «Открыть».
    ROW.replace("Утренний образ пушем?", "На тебе в понедельник")
    .replace("Включить", "Открыть")
    .replace('href="PushAsk.dc.html"', 'href="AccPay.dc.html"')
    .replace("Больше не предлагать", "Скрыть до понедельника")
)
PROFILE = '<a href="Profile.dc.html" aria-label="Профиль"'

H1 = ("<h1 style=\"margin: 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; "
      "letter-spacing: -0.02em; font-size: 30px; line-height: 34px; text-wrap: balance; "
      "text-shadow: 0 1px 8px rgba(0,0,0,.35)\">")
P = '<p style="margin: 6px 0 0; font-size: 14px; line-height: 20px; color: rgba(255,255,255,.86); text-wrap: pretty">'

OUT: dict[str, tuple[str, str]] = {}

# Д8. Образ вещами, реакции на месте, строка про понедельник ────────────────────────────────
s = title(load("TodayFlat.dc.html"), "Сегодня: образ вещами, на фото в понедельник")
assert s.count(PROFILE) == 1
s = s.replace(PROFILE, ROW + PROFILE)
old = "Сегодня без примерки на тебе. Вот образ по вещам: пальто сверху, свитер под него."
assert s.count(old) == 1
s = s.replace(old, "Дождь и +6: пальто сверху, свитер под него.")
OUT["FreeTodayFlat.dc.html"] = ("Д8 · Сегодня у бесплатной: образ вещами", s)

# Д9. Есть любимые образы на фото: показываем один из них, оплаты на кадре нет ───────────────
s = title(load("TodayWall.dc.html"), "Сегодня: из любимых, на фото в понедельник")
assert s.count(PROFILE) == 1
s = s.replace(PROFILE, ROW + PROFILE)
a = s.index('<section aria-label="Образ на сегодня"')
b = s.index("</section>", a) + len("</section>")
sec = s[a:b]
add = sec[sec.index('<a href="AddSheet.dc.html"'):sec.index("</a>", sec.index('<a href="AddSheet.dc.html"')) + 4]
add = add.replace("flex: 1; height: 56px;", "margin-top: 20px; height: 56px;")
head = sec[:sec.index("<span style=\"margin-bottom: 6px;")]
new = (
    head
    + '<span style="margin-bottom: 6px; font-size: 13px; line-height: 18px; font-weight: 600; text-shadow: 0 1px 8px rgba(0,0,0,.45)">Ты выбрала его 15 октября</span>'
    + H1 + "Из любимых</h1>"
    + P + "Образ на сегодня собран вещами, он внизу.</p>"
    + add
    + '<p style="margin: 10px 0 0; font-size: 13px; line-height: 18px; color: rgba(255,255,255,.78); text-wrap: pretty">'
    "Новая своя вещь, и я примерю образ с ней на тебе уже на этой неделе.</p>"
    + "</section>"
)
s = s[:a] + new + s[b:]
OUT["FreeTodayLiked.dc.html"] = ("Д9 · Сегодня у бесплатной: из любимых", s)

for name, (_t, html) in OUT.items():
    (SRC / name).write_text(html)

canvas_path = SRC / "canvas.json"
canvas = json.loads(canvas_path.read_text())
backup = SRC / "canvas.backup-2026-11-16b.json"
if not backup.exists():
    shutil.copy(canvas_path, backup)
Y = max(b["y"] + b["h"] for b in canvas["boards"].values() if not b.get("_free")) + 400
if "FreeTodayFlat.dc.html" in canvas["boards"]:
    Y = canvas["boards"]["FreeTodayFlat.dc.html"]["y"]
for n, name in enumerate(OUT):
    canvas["boards"][name] = {"x": n * 470, "y": Y, "w": 390, "h": 844, "title": OUT[name][0]}
    if name not in canvas["order"]:
        canvas["order"].append(name)
canvas["notes"]["free_title"] = {"x": 0, "y": Y - 190, "text": "Фаза 2: бесплатное по неделям", "kind": "title1"}
canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
print("ok", list(OUT), "y", Y)
