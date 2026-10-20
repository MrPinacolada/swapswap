"""Волна 2, 20.10: лента на холсте — «колонка без капсулы» (вариант 1, выбор владельца).

Как в приложении (`mobile/src/screens/shop2/FeedCard2.tsx`, строка «Компоновка» в
`12-wave2-canvas-check.md`):
- справа колонка значков прямо на фото, без капсулы, кругов и стекла: «Нравится» 32 и «Не моё» 30
  в коробках 64 × 44, ниже «Похожие», «Примерить», «В шкаф» 26 с подписями 11/13; ширина 64, от
  края 4, низ на 128 (44 над баром); нажатые — сердце заливкой акцента, крестик белым кругом;
- слева текст без стекла по строкам: бренд 700 12/16 с разрядкой, название 700 20/25, цена текстом
  (Unbounded 800 20), «В магазин» 40; под текстом мягкое затемнение снизу (набирается за 88 px над
  брендом, на холсте плотность .45 — в приложении она по светлоте кадра, .3–.78);
- пэкшот 13а: текст и значки тёмные, затемнения нет, у значков светлый ореол цвета фона;
- подписи первого раза (13г′, 13с) — слева от сердца и крестика; скелет загрузки 13л — колонкой.

Запуск из `canvas-src/`: `python3 tools/build_feed_column.py swapnew`. Идемпотентен: артборд без
капсулы пропускается.
"""

import os
import re
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")

FILES = [
    "Feed", "FeedDismiss", "FeedGo", "FeedInWardrobe", "FeedNew", "FeedOffline", "FeedQuery",
    "FeedSaved", "FeedSavedFirst", "FeedSimilar", "FeedSoldOut", "FeedSquare", "FeedTall",
    "FeedTryOn", "FeedTryOnDone",
]
LIGHT = {"FeedSquare"}

INK = "#272128"
SURF = "#fdf7f9"
ACCENT = "#a8425f"
HEART = "M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"
# Тень значков на фото (макет варианта 1: drop-shadow 0 1 3 / .35) и ореол цвета фона на пэкшоте.
SH_DARK = "drop-shadow(0 1px 3px rgba(0,0,0,.38))"
SH_LIGHT = f"drop-shadow(0 0 1.5px {SURF}) drop-shadow(0 0 3px {SURF})"
LABEL_DARK = "text-shadow: 0 1px 4px rgba(0,0,0,.42)"
LABEL_LIGHT = f"text-shadow: 0 0 4px {SURF}"
TEXT_SHADOW = "text-shadow: 0 1px 6px rgba(0,0,0,.45)"
# Затемнение под текстом: 88 px нарастает над брендом, дальше густеет к бару.
SCRIM_A = 0.45
SCRIM = (
    '<div aria-hidden="true" style="position: absolute; left: -16px; right: -80px; top: -88px; bottom: -44px; '
    "z-index: -1; pointer-events: none; background: linear-gradient("
    f"rgba(20,17,19,0) 0px, rgba(20,17,19,{0.3 * SCRIM_A:.2f}) 40px, rgba(20,17,19,{0.66 * SCRIM_A:.2f}) 70px, "
    f'rgba(20,17,19,{0.8 * SCRIM_A:.2f}) 88px, rgba(20,17,19,{SCRIM_A:.2f}) 100%)"></div>'
)

CAP_OPEN = re.compile(r'<div style="position: absolute; right: 12px; bottom: 128px; width: 76px; padding: 8px 0 12px;[^"]*">')
TEXT_OPEN = re.compile(
    r'<div style="position: absolute; left: 18px; right: \d+px; bottom: 128px; display: flex; flex-direction: column; color: ([^"]+)">'
)
GLASS_SPAN = re.compile(
    r'<span style="display: block; width: fit-content; max-width: 100%; box-sizing: border-box; margin-left: -6px; '
    r'padding: [^;]+; border-radius: 8px; backdrop-filter: blur\(20px\); -webkit-backdrop-filter: blur\(20px\); ">'
)


def block(s, start):
    """Сбалансированный `<div …>…</div>` с позиции `start`."""
    depth = 0
    for m in re.finditer(r"<(/?)div\b[^>]*>", s[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return s[start : start + m.end()]
    raise ValueError("несбалансированный div")


def reaction(open_tag, inner_svg, kind, on, light):
    tag = "a" if open_tag.startswith("<a ") else "button"
    attrs = re.sub(r' style="[^"]*"', "", open_tag[len(tag) + 2 : -1]).strip()
    style = (
        "width: 64px; height: 44px; border: 0; padding: 0; background: transparent; display: flex; "
        f"align-items: center; justify-content: center; text-decoration: none; filter: {SH_LIGHT if light else SH_DARK}"
    )
    ink = INK if light else "#ffffff"
    if kind == "heart":
        svg = (
            f'<svg width="32" height="32" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: {ACCENT}; stroke: none"><path d="{HEART}"/></svg>'
            if on
            else f'<svg width="32" height="32" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {ink}; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round"><path d="{HEART}"/></svg>'
        )
    else:
        cut = SURF if light else INK
        svg = (
            f'<svg width="30" height="30" viewBox="0 0 24 24" aria-hidden="true" style="flex: none"><circle cx="12" cy="12" r="10" fill="{ink}"/><path d="M8.6 8.6l6.8 6.8M15.4 8.6l-6.8 6.8" fill="none" stroke="{cut}" stroke-width="1.9" stroke-linecap="round"/></svg>'
            if on
            else f'<svg width="30" height="30" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {ink}; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><path d="M6 6l12 12M18 6L6 18"/></svg>'
        )
    assert "<svg" in inner_svg
    return f"<{tag} {attrs} style=\"{style}\">{svg}</{tag}>"


def action(a, light):
    out = a
    for old, new in [
        ("width: 76px", "width: 64px"),
        ("gap: 3px", "gap: 2px"),
        ('<svg width="28" height="28"', '<svg width="26" height="26"'),
        ("filter: drop-shadow(0 1px 3px rgba(0,0,0,.5))", f"filter: {SH_LIGHT if light else SH_DARK}"),
        ("line-height: 14px", "line-height: 13px"),
        (TEXT_SHADOW, LABEL_LIGHT if light else LABEL_DARK),
    ]:
        assert old in out, f"нет {old!r} в действии"
        out = out.replace(old, new)
    if light:
        out = out.replace("color: #ffffff", f"color: {INK}")
    return out


def column(cap, light):
    inner = cap[cap.index(">") + 1 : -len("</div>")]
    m = re.match(r"(<(a|button) [^>]*>)(<svg.*?</svg>)</\2>", inner)
    heart_open, heart_svg = m.group(1), m.group(3)
    inner = inner[m.end() :]
    m = re.match(r"(<(a|button) [^>]*>)(<svg.*?</svg>)</\2>", inner)
    cross_open, cross_svg = m.group(1), m.group(3)
    inner = inner[m.end() :]
    inner = re.sub(r'^<span aria-hidden="true" style="width: 28px; height: 1px;[^"]*"></span>', "", inner)
    acts = re.findall(r"<a [^>]*>.*?</a>", inner)
    assert len(acts) == 3 and "".join(acts) == inner, "ждали три действия"
    saved = f"background: {ACCENT}" in heart_open
    dismissed = "background: #272128" in cross_open
    return (
        '<div style="position: absolute; right: 4px; bottom: 128px; z-index: 2; width: 64px; display: flex; flex-direction: column; align-items: center">'
        + reaction(heart_open, heart_svg, "heart", saved, light)
        + '<span aria-hidden="true" style="height: 4px"></span>'
        + reaction(cross_open, cross_svg, "cross", dismissed, light)
        + '<span aria-hidden="true" style="height: 20px"></span>'
        + '<div style="display: flex; flex-direction: column; align-items: center; gap: 12px">'
        + "".join(action(a, light) for a in acts)
        + "</div></div>"
    )


def text_block(tb, light):
    m = TEXT_OPEN.match(tb)
    ink = m.group(1)
    out = m.group(0).replace("left: 18px", "left: 16px")
    out = re.sub(r"right: \d+px", "right: 80px", out, count=1).replace("bottom: 128px;", "bottom: 128px; z-index: 1;")
    body = tb[m.end() :]
    if not light:
        body = SCRIM + body
    body = GLASS_SPAN.sub('<span style="display: block">', body)
    body = body.replace('<div style="display: flex; flex-direction: column; padding-left: 6px">', '<div style="display: flex; flex-direction: column">')
    body = body.replace(
        "font-size: 12px; line-height: 15px; font-weight: 600; letter-spacing: .36px;",
        "font-size: 12px; line-height: 16px; font-weight: 700; letter-spacing: .72px;",
    )
    body = body.replace("color: rgba(255,255,255,.82); " + TEXT_SHADOW, "color: rgba(255,255,255,.86); " + TEXT_SHADOW)
    body = body.replace('<span style="display: block; height: 3px"></span>', '<span style="display: block; height: 2px"></span>')
    shadow = "" if light else f"; {TEXT_SHADOW}"
    price = (
        "flex: none; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-size: 20px; line-height: 24px; "
        f"font-weight: 800; letter-spacing: -.4px; color: {ink}{shadow}"
    )
    body, n_price = re.subn(
        r'<span style="flex: none; height: 44px; display: flex; align-items: center; padding: 0 14px; border-radius: 22px; background: #232323; color: #ffffff; font-size: 16px; font-weight: 700">([^<]+)</span>',
        lambda p: f'<b style="{price}">{p.group(1)}</b>',
        body,
    )
    body, n_sold = re.subn(
        r'<span style="flex: none; font-size: 15px; line-height: 24px; color: rgba\(255,255,255,.6\); text-decoration: line-through">([^<]+)</span>',
        lambda p: f'<b style="{price}; opacity: .6; text-decoration: line-through">{p.group(1)}</b>',
        body,
    )
    assert n_price + n_sold == 1, "ждали одну цену"
    body = body.replace(
        '<div style="display: flex; align-items: center; gap: 8px; margin-top: 12px">',
        '<div style="display: flex; align-items: center; gap: 14px; margin-top: 12px">',
    )
    body = body.replace(
        "flex: none; height: 44px; display: flex; align-items: center; gap: 6px; padding: 0 16px; border-radius: 22px;",
        "flex: none; height: 40px; display: flex; align-items: center; gap: 6px; padding: 0 16px; border-radius: 20px;",
    )
    assert "backdrop-filter" not in body, "стекло под строками осталось"
    return out + body


def rebuild(name):
    path = os.path.join(root, name + ".dc.html")
    s = open(path, encoding="utf-8").read()
    m = CAP_OPEN.search(s)
    if not m:
        print(name, "— уже без капсулы")
        return
    light = name in LIGHT
    cap = block(s, m.start())
    s = s.replace(cap, column(cap, light), 1)
    t = TEXT_OPEN.search(s)
    tb = block(s, t.start())
    s = s.replace(tb, text_block(tb, light), 1)
    # Бар поверх затемнения: диск «+» выступает над баром на 34 px.
    s = s.replace(
        '<nav aria-label="Разделы" style="position: absolute; left: 0; right: 0; bottom: 0;',
        '<nav aria-label="Разделы" style="position: absolute; left: 0; right: 0; bottom: 0; z-index: 3;',
        1,
    )
    # Подписи первого раза — слева от сердца (центр 470) и крестика (центр 518).
    s = s.replace('role="status" style="position: absolute; right: 96px; top: 415px;', 'role="status" style="position: absolute; right: 72px; top: 453px; z-index: 2;')
    s = s.replace('role="status" style="position: absolute; right: 96px; top: 475px;', 'role="status" style="position: absolute; right: 72px; top: 501px; z-index: 2;')
    assert "border-radius: 38px" not in s
    open(path, "w", encoding="utf-8").write(s)
    print(name, "ок")


def loading():
    path = os.path.join(root, "FeedLoading.dc.html")
    s = open(path, encoding="utf-8").read()
    old = '<div aria-hidden="true" style="position: absolute; right: 12px; bottom: 128px; width: 76px; height: 300px; border-radius: 38px; background: rgba(255,255,255,.12)"></div>'
    if old not in s:
        print("FeedLoading — уже без капсулы")
        return
    sk = "background: rgba(255,255,255,.12)"
    act = lambda top: (
        f'<span style="display: flex; flex-direction: column; align-items: center; gap: 5px; margin-top: {top}px">'
        f'<span style="display: block; width: 24px; height: 24px; border-radius: 7px; {sk}"></span>'
        f'<span style="display: block; width: 44px; height: 8px; border-radius: 4px; {sk}"></span></span>'
    )
    new = (
        '<div aria-hidden="true" style="position: absolute; right: 4px; bottom: 130px; width: 64px; display: flex; flex-direction: column; align-items: center">'
        f'<span style="display: block; width: 30px; height: 30px; border-radius: 15px; {sk}"></span>'
        f'<span style="display: block; width: 30px; height: 30px; margin-top: 16px; border-radius: 15px; {sk}"></span>'
        + act(30) + act(15) + act(15)
        + "</div>"
    )
    s = s.replace(old, new)
    s = s.replace(
        'aria-label="Загружаю вещь" style="position: absolute; left: 16px; right: 16px; bottom: 120px;',
        'aria-label="Загружаю вещь" style="position: absolute; left: 16px; right: 80px; bottom: 128px;',
    )
    s = s.replace(
        f'<div style="display: flex; gap: 12px; margin-top: 12px"><span style="display: block; width: 76px; height: 24px; margin-top: 10px; border-radius: 6px; {sk}"></span><span style="display: block; width: 132px; height: 44px; margin-top: 0px; border-radius: 22px; {sk}"></span></div>',
        f'<div style="display: flex; align-items: center; gap: 14px; margin-top: 12px"><span style="display: block; width: 92px; height: 20px; border-radius: 6px; {sk}"></span><span style="display: block; width: 124px; height: 40px; border-radius: 20px; {sk}"></span></div>',
    )
    open(path, "w", encoding="utf-8").write(s)
    print("FeedLoading ок")


for f in FILES:
    rebuild(f)
loading()
