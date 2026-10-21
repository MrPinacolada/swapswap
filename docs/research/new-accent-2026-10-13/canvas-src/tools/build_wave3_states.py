"""Волна 3, 20.10: дорисовки до кода (`14-wave3-spec.md`, раздел «Гейт ux по дорисовкам», бриф impeccable
подтверждён владельцем). Новые артборды рядом с соседями; соседей не перестраиваем.

- `StarsCardNoMatch` — карта знака, вещи есть, под знак ничего (Z2б), из `StarsCard`;
- `MoodResultBottom` — строка «Вещи в твоём направлении · из магазинов ›» ниже реакции (правка на месте);
- `StyleExplain`, `StyleExplainSaved` — «Что учитываю в образах» (10г) и он же с тостом после правки;
- `FeedTryOnFail` — сбой примерки на карточке (13е″), `FeedTryOnFailInsert` — вставкой (13е‴);
- `ProfilePhotoDelete` — шторка «Удалить твоё фото?»; ссылка «Удалить фото» в `ProfilePhoto` ведёт на неё.

Запуск из `canvas-src/`: `python3 tools/build_wave3_states.py swapnew`. Идемпотентен.
"""

import json
import os
import re
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")
INK, MUTED, LINE, SURF, PAPER, ROSE = "#272128", "#6b5e64", "#e6d6dc", "#fdf7f9", "#f4ebef", "#9b3a57"
CHEV = (
    '<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    'stroke: {c}; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg>'
)
BACK = (
    '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    'stroke: #272128; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg>'
)
REFRESH = (
    '<svg width="{s}" height="{s}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    'stroke: {c}; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round">'
    '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/></svg>'
)


def rd(name):
    return open(os.path.join(root, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


def with_body(template, body):
    """Тот же файл-обёртка (helmet, скрипт превью), новое тело."""
    s = rd(template)
    i = s.index("</helmet>") + len("</helmet>")
    j = s.index("</x-dc>")
    return s[:i] + "\n" + body + "\n" + s[j:]


# ── 10г «Что учитываю в образах» ─────────────────────────────────────────────────────────────


def explain(toast=False):
    def row(label, value, actions, first=False, swatches=None):
        acts = "".join(
            f'<a href="{href}" style="display: flex; align-items: center; min-height: 44px; padding: 0 2px; '
            f'font-size: 14px; font-weight: 600; color: {ROSE}; text-decoration: none; white-space: nowrap">{t}</a>'
            for t, href in actions
        )
        sw = ""
        if swatches:
            sw = '<span aria-hidden="true" style="display: flex; gap: 4px; margin: 4px 0 2px">' + "".join(
                f'<span style="width: 16px; height: 16px; border-radius: 8px; background: {h}; box-shadow: 0 0 0 1px {LINE}"></span>'
                for h in swatches
            ) + "</span>"
        return (
            f'<div style="display: flex; align-items: center; gap: 10px; min-height: 56px; padding: 7px 14px; '
            f'{"" if first else f"border-top: 1px solid {LINE};"}">'
            f'<span style="flex: 1; min-width: 0; display: flex; flex-direction: column">'
            f'<span style="font-size: 15px; line-height: 20px; font-weight: 600">{label}</span>{sw}'
            f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">{value}</span></span>'
            f'<span style="flex: none; display: flex; gap: 12px">{acts}</span></div>'
        )

    rows = "".join(
        [
            row("Палитра", "молочный, графит, бордо", [("изменить", "MoodColors.dc.html")], first=True,
                swatches=["#F4F1EC", "#CEC8C2", "#686C70", "#393C40", "#64232E", "#B18C70"]),
            row("Мудборд", "Тихий шёлк · Собранная · Тёплый графит", [("изменить", "MoodResult.dc.html")]),
            row("Знак", "Скорпион, Венера в Весах", [("изменить", "StarsDate.dc.html"), ("убрать", "StyleExplain.dc.html")]),
            row(
                "Не предлагаю",
                "Мини, принты" + ("" if toast else ". Стразы узнаю не всегда"),
                [("изменить", "MoodWords.dc.html")],
            ),
            row("Сохранённое и скрытое", "12 сохранила, 7 скрыла", [("Вернуть скрытое", "StyleExplain.dc.html")]),
            row("Шкаф и мерки", "9 вещей, размер 44, твоё фото", [("изменить", "ProfileEdit.dc.html")]),
            row("Город и погода", "Казань", [("изменить", "CityPick.dc.html")]),
        ]
    )
    foot = (
        f'<div style="flex: none; margin-top: 12px; display: flex; flex-direction: column; gap: 4px; font-size: 13px; line-height: 18px; color: {MUTED}">'
        "<span>Дату рождения в подборе не использую, только знак. Переписку, точное место и данные других приложений не учитываю.</span>"
        "<span>Подбор меняет только порядок показа.</span>"
        "<span>Поменяла здесь, изменится с завтрашнего утра.</span>"
        f'<a href="ProfileDocs.dc.html" style="display: flex; align-items: center; min-height: 44px; font-weight: 600; color: {ROSE}; text-decoration: none">Как это работает ›</a></div>'
    )
    toast_html = (
        '<div role="status" style="position: absolute; left: 16px; right: 16px; bottom: 34px; display: flex; align-items: center; '
        f'gap: 10px; min-height: 52px; padding: 0 16px; border-radius: 14px; background: {INK}; color: {SURF}; '
        'font-size: 15px; line-height: 20px; font-weight: 600; box-shadow: 0 8px 24px rgba(39,33,40,.18)">'
        '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: #f5c6a6; '
        'stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>'
        "Готово. В образах будет с завтрашнего утра</div>"
        if toast
        else ""
    )
    return (
        f'<div style="position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 20px 34px; '
        f"display: flex; flex-direction: column; background: {PAPER}; color: {INK}; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden\">"
        f'<a href="StyleDone.dc.html" aria-label="Назад" style="width: 44px; height: 44px; margin: 4px 0 0 -10px; display: flex; align-items: center; justify-content: center">{BACK}</a>'
        "<h1 style=\"margin: 6px 0 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; letter-spacing: -0.02em; "
        'font-size: 22px; line-height: 27px; text-wrap: balance">Что учитываю в образах</h1>'
        f'<p style="margin: 6px 0 0; font-size: 14px; line-height: 20px; color: {MUTED}">Вот что я знаю о тебе и как это использую. Всё можно поправить.</p>'
        f'<div style="flex: none; margin-top: 14px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; overflow: hidden">{rows}</div>'
        f"{foot}{toast_html}</div>"
    )


# ── 13е″ / 13е‴ сбой фоновой примерки ─────────────────────────────────────────────────────────


def tryon_fail_card():
    s = rd("FeedTryOn.dc.html")
    s = s.replace(
        "<b style=\"font-size: 17px; line-height: 22px\">Примеряю пальто на тебе</b>",
        '<b style="font-size: 17px; line-height: 22px">Не получилось примерить пальто</b>',
    )
    s = s.replace(
        "Около минуты. Листай дальше:<br>готовую покажу следующей",
        "Попытка не потратилась.<br>Можно попробовать ещё раз",
    )
    s = re.sub(r'<span style="position: relative; width: 160px; height: 4px;.*?</span></span>', "", s, count=1)
    old = re.search(r'<a href="FeedTryOn\.dc\.html" aria-label="Примеряю".*?</a>', s).group(0)
    new = (
        '<a href="FeedTryOn.dc.html" aria-label="Повторить примерку" style="display: flex; flex-direction: column; align-items: center; '
        'gap: 2px; width: 64px; min-height: 44px; text-decoration: none; color: #ffffff"><span style="position: relative; display: flex; '
        'filter: drop-shadow(0 1px 3px rgba(0,0,0,.38))">' + REFRESH.format(s=26, c="currentColor") + "</span>"
        '<span style="font-size: 11px; line-height: 13px; font-weight: 600; color: #ffffff; white-space: nowrap; '
        'text-shadow: 0 1px 4px rgba(0,0,0,.42)">Повторить</span></a>'
    )
    return s.replace(old, new)


def tryon_fail_insert():
    s = rd("FeedPushAsk.dc.html")
    i = s.index('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 600px;')
    j = s.index('<div style="position: absolute; left: 16px; right: 10px; top: 54px; z-index: 5;')
    body = (
        '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 600px; display: flex; align-items: center; '
        'justify-content: center; background: #141113"><span style="width: 250px; height: 330px; display: flex; align-items: center; '
        'justify-content: center; padding: 18px; box-sizing: border-box; border-radius: 22px; background: #2a2428; opacity: .62">'
        '<img src="/_blob/2a043e6b49fab4b10f417e41ad4ea673" alt="Пальто с поясом, SELA" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
        '<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 200px; background: linear-gradient(to bottom, rgba(20,17,19,0), #141113)"></div></div>'
        '<div style="position: absolute; left: 16px; right: 16px; bottom: 208px; display: flex; flex-direction: column; gap: 10px">'
        '<b style="display: block; font-size: 26px; line-height: 31px; font-weight: 700; letter-spacing: -0.02em; text-wrap: balance">Не получилось примерить пальто</b>'
        '<span style="display: block; font-size: 16px; line-height: 22px; color: rgba(255,255,255,.82); text-wrap: pretty">Попытка не потратилась. Можно попробовать ещё раз.</span></div>'
        '<div style="position: absolute; left: 16px; right: 16px; top: 652px; display: grid; grid-template-columns: 1fr 1.6fr; gap: 10px">'
        '<a href="Feed.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 28px; '
        'box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.35); color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Закрыть</a>'
        '<a href="FeedTryOn.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 28px; '
        f'background: {SURF}; color: {INK}; text-decoration: none; font-size: 16px; font-weight: 600">'
        + REFRESH.format(s=20, c=INK)
        + "Повторить</a></div>"
    )
    return s[:i] + body + s[j:]


# ── шторка «Удалить твоё фото?» ───────────────────────────────────────────────────────────────


def photo_delete():
    s = rd("ProfilePhoto.dc.html")
    i = s.rindex("<section")
    j = s.index("</section>", i) + len("</section>")
    sheet = (
        '<section role="dialog" aria-label="Удалить твоё фото?" style="position: absolute; left: 0; right: 0; bottom: 0; '
        f'padding: 10px 24px 34px; background: {SURF}; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
        '<b style="font-size: 20px; line-height: 26px">Удалить твоё фото?</b>'
        f'<p style="margin: 8px 0 0; font-size: 16px; line-height: 23px; color: {INK}; text-wrap: pretty">Образы останутся, просто без кадра. '
        "Удалю фото и кадры примерок на нём. Фигура станет готовой моделью по твоему размеру.</p>"
        f'<p style="margin: 8px 0 0; font-size: 14px; line-height: 20px; color: {MUTED}">Примерка, которая идёт, остановится. '
        "Новое фото можно добавить в любой момент.</p>"
        '<a href="ProfileNoPhoto.dc.html" style="margin-top: 20px; height: 56px; display: flex; align-items: center; justify-content: center; '
        'border-radius: 14px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Удалить фото</a>'
        '<a href="ProfilePhoto.dc.html" style="margin-top: 10px; height: 48px; display: flex; align-items: center; justify-content: center; '
        f'border-radius: 13px; box-shadow: inset 0 0 0 1.5px {LINE}; color: {INK}; text-decoration: none; font-size: 15px; font-weight: 600">Оставить</a>'
        "</section>"
    )
    return s[:i] + sheet + s[j:]


def link_photo_delete():
    s = rd("ProfilePhoto.dc.html")
    old = '<a href="ProfileNoPhoto.dc.html" style="margin-top: 10px; display: flex; align-items: center; min-height: 44px; color: #6b5e64; text-decoration: none; font-size: 14px">Удалить фото</a>'
    new = old.replace("ProfileNoPhoto.dc.html", "ProfilePhotoDelete.dc.html")
    if new in s:
        return s
    assert old in s, "ProfilePhoto: ссылка «Удалить фото» не на месте"
    return s.replace(old, new)


# ── Z2б: вещи есть, под знак ничего ──────────────────────────────────────────────────────────


def stars_no_match():
    s = rd("StarsCard.dc.html")
    start = s.index('<div style="position: relative; display: flex; gap: 8px; margin-top: 10px">')
    end = s.index('<a href="FeedQuery.dc.html"', start)
    new = (
        '<p style="position: relative; margin: 10px 0 0; max-width: 310px; font-size: 14px; line-height: 20px; '
        'color: #D8CFD5; text-wrap: pretty">Пока в Шкафу нет вещей в этом духе. Это не про твой вкус, просто у '
        "знака свои любимые оттенки.</p>"
        '<a href="FeedQuery.dc.html" style="position: relative; display: flex; align-items: center; align-self: flex-start; '
        'min-height: 44px; font-size: 14px; line-height: 18px; font-weight: 600; color: #F4EAEB; text-decoration: none">'
        "Что подойдёт из магазинов-партнёров ›</a>"
    )
    return s[:start] + new + s[end:]


NEW = {
    "StyleExplain.dc.html": ("10г · Что учитываю в образах", 2250, 35476),
    "StyleExplainSaved.dc.html": ("10г′ · Поправила: тост", 3000, 35476),
    "FeedTryOnFail.dc.html": ("13е″ · Не получилось: на карточке", 3000, 20432),
    "FeedTryOnFailInsert.dc.html": ("13е‴ · Не получилось: вставка", 3750, 20432),
    "ProfilePhotoDelete.dc.html": ("15в′ · Удалить фото?", 3750, 25848),
    "StarsCardNoMatch.dc.html": ("Z2б · Вещи есть, под знак ничего", 4500, 39088),
}

wr("StyleExplain.dc.html", with_body("StyleDone.dc.html", explain()))
wr("StyleExplainSaved.dc.html", with_body("StyleDone.dc.html", explain(toast=True)))
wr("FeedTryOnFail.dc.html", tryon_fail_card())
wr("FeedTryOnFailInsert.dc.html", tryon_fail_insert())
wr("ProfilePhotoDelete.dc.html", photo_delete())
wr("ProfilePhoto.dc.html", link_photo_delete())
wr("StarsCardNoMatch.dc.html", stars_no_match())

canvas_path = os.path.join(root, "canvas.json")
canvas = json.load(open(canvas_path, encoding="utf-8"))
for name, (title, x, y) in NEW.items():
    taken = [k for k, b in canvas["boards"].items() if b["x"] == x and b["y"] == y and k != name]
    assert not taken, f"{name}: место занято {taken}"
    canvas["boards"][name] = {"h": 844, "is_interactive": True, "title": title, "w": 390, "x": x, "y": y}
    if name not in canvas["order"]:
        canvas["order"].append(name)
json.dump(canvas, open(canvas_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("ok")
