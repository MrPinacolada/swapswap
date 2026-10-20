"""Волна 2, 20.10: правка 13а на светлом пэкшоте и четыре новых артборда ленты.

Решения владельца 20.10 (спека `11-wave2-spec.md`, «Решено после гейтов»):
- 13а — на светлом кадре шапка, бренд, название и строка «почему» тёмные без тени, плашка плотнее;
- 13г′ `FeedSavedFirst` — первое сердце: подпись «В Шкафу, в «Из магазинов»» у круга, один раз;
- 13с `FeedDismiss` — крестик залит, в первый раз подпись «Больше не покажу»;
- 13т `FeedLookCard`, 13у `FeedPushAsk` — вставки остаются, карточкой на весь экран.
Плюс подпись подбора без города («в магазинах»).

Запуск из `canvas-src/`: `python3 tools/build_wave2_feed.py swapnew`. Идемпотентен: новые артборды
собираются из `Feed` / `FeedSaved`, правки старых проверяют, что заменяемый текст на месте.
"""

import json
import os
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")


def rd(name):
    return open(os.path.join(root, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


def sub(s, old, new, count=1, *, name=""):
    # Уже применено — не трогаем. Проверка до подсчёта: новый текст может начинаться со старого,
    # и повторный запуск дописал бы его ещё раз.
    if new in s:
        return s
    n = s.count(old)
    assert n == count, f"{name}: ждали {count} вхождений, нашли {n}: {old[:90]!r}"
    return s.replace(old, new)


INK = "#272128"
SHADOW = "text-shadow: 0 1px 6px rgba(0,0,0,.45)"
PLATE = "background: rgba(20,17,19,.24)"

# ── 13а: светлый пэкшот ────────────────────────────────────────────────────────────────────────
# Плашка .62: белое 11 pt на ней поверх #fdf7f9 даёт ~5,2:1 (при .55 было бы 4,1 — мало).
s = rd("FeedSquare.dc.html")
n = "FeedSquare"
s = sub(s, "background: rgba(255,255,255,.95); box-shadow: 0 0 3px rgba(0,0,0,.25)", "background: rgba(39,33,40,.82)", name=n)
s = sub(s, "background: rgba(255,255,255,.38); box-shadow: 0 0 3px rgba(0,0,0,.25)", "background: rgba(39,33,40,.2)", 4, name=n)
s = sub(s, PLATE, "background: rgba(20,17,19,.62)", name=n)
s = sub(s, "bottom: 128px; display: flex; flex-direction: column; color: #ffffff", f"bottom: 128px; display: flex; flex-direction: column; color: {INK}", name=n)
s = sub(s, f"color: rgba(255,255,255,.82); {SHADOW}\">ЭКОНИКА", "color: rgba(39,33,40,.72)\">ЭКОНИКА", name=n)
s = sub(s, f"font-weight: 700; {SHADOW}\">Демисезонные лоферы", "font-weight: 700\">Демисезонные лоферы", name=n)
s = sub(s, "text-decoration: none; color: #ffffff\"><span style=\"flex: none; display: flex; gap: 4px\">", f"text-decoration: none; color: {INK}\"><span style=\"flex: none; display: flex; gap: 4px\">", name=n)
s = sub(s, "background: #fdf7f9; border-radius: 6px; box-shadow: 0 0 0 1.5px #fdf7f9;", "background: #ffffff; border-radius: 6px; box-shadow: 0 0 0 1px rgba(39,33,40,.14);", 2, name=n)
s = sub(s, f"line-height: 17px; {SHADOW}\">Закроет", "line-height: 17px\">Закроет", name=n)
s = sub(s, f"color: rgba(255,255,255,.88); {SHADOW}\">к нему", "color: rgba(39,33,40,.78)\">к нему", name=n)
s = sub(s, f"background: #fdf7f9; color: {INK}\">В магазин", f"background: #fdf7f9; color: {INK}; box-shadow: inset 0 0 0 1.5px rgba(39,33,40,.22)\">В магазин", name=n)
s = sub(s, f"<b style=\"font-size: 18px; line-height: 24px; {SHADOW}; white-space: nowrap\">Для тебя", f"<b style=\"font-size: 18px; line-height: 24px; color: {INK}; white-space: nowrap\">Для тебя", name=n)
s = sub(
    s,
    "color: #ffffff; text-decoration: none; position: relative; border: 0; padding: 0; background: transparent; flex: none; filter: drop-shadow(0 1px 3px rgba(0,0,0,.45))\"><svg width=\"24\" height=\"24\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" style=\"flex: none; fill: none; stroke: #ffffff;",
    f"color: {INK}; text-decoration: none; position: relative; border: 0; padding: 0; background: transparent; flex: none\"><svg width=\"24\" height=\"24\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" style=\"flex: none; fill: none; stroke: {INK};",
    name=n,
)
wr("FeedSquare.dc.html", s)

# ── Общее для новых артбордов ──────────────────────────────────────────────────────────────────
FEED = rd("Feed.dc.html")
SAVED = rd("FeedSaved.dc.html")

# Плашка: верх 844 − 128 − 316 = 400; центр сердца 432, центр крестика 492.
CAPTION = (
    '<div role="status" style="position: absolute; right: 96px; top: {top}px; height: 34px; display: flex; '
    "align-items: center; padding: 0 12px; box-sizing: border-box; border-radius: 17px; "
    "background: rgba(20,17,19,.72); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); "
    "box-shadow: 0 2px 10px rgba(0,0,0,.22); color: #ffffff; font-size: 14px; line-height: 18px; "
    'font-weight: 600; white-space: nowrap">{text}</div>\n'
)


def with_title(s, title):
    return s.replace(s[s.index("<title>") : s.index("</title>") + 8], f"<title>{title}</title>")


def before_header(s, block):
    """Вставка поверх кадра, но под шапкой: перед строкой шапки «Для тебя»."""
    anchor = '<div style="position: absolute; left: 16px; right: 10px; top: 54px; z-index: 5;'
    assert s.count(anchor) == 1
    return s.replace(anchor, block + anchor)


# ── 13г′ FeedSavedFirst ────────────────────────────────────────────────────────────────────────
s = with_title(SAVED, "Лента: первое сердце")
s = before_header(s, CAPTION.format(top=415, text="В Шкафу, в «Из магазинов»"))
wr("FeedSavedFirst.dc.html", s)

# ── 13с FeedDismiss ────────────────────────────────────────────────────────────────────────────
X_OFF = (
    '<button type="button" aria-label="Не моё" style="width: 48px; height: 48px; border: 0; border-radius: 24px; '
    "background: rgba(255,255,255,.22); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.35); display: flex; "
    'align-items: center; justify-content: center"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" '
    'style="flex: none; fill: none; stroke: #ffffff;'
)
# Нажатое — как нажатое сердце: сплошная заливка и белый знак (тёмная, чтобы не спутать с белым
# кругом ненажатого сердца над ним).
X_ON = (
    '<button type="button" aria-label="Не моё" aria-pressed="true" style="width: 48px; height: 48px; border: 0; '
    f"border-radius: 24px; background: {INK}; box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.55); display: flex; "
    'align-items: center; justify-content: center"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" '
    'style="flex: none; fill: none; stroke: #ffffff;'
)
s = with_title(FEED, "Лента: не моё")
assert s.count(X_OFF) == 1
s = s.replace(X_OFF, X_ON)
s = before_header(s, CAPTION.format(top=475, text="Больше не покажу"))
wr("FeedDismiss.dc.html", s)

# ── Вставки: кадр ленты без вещи (шапка и бар те же) ──────────────────────────────────────────
photo_start = FEED.index('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px;')
header_start = FEED.index('<div style="position: absolute; left: 16px; right: 10px; top: 54px; z-index: 5;')
SHELL_HEAD, SHELL_TAIL = FEED[:photo_start], FEED[header_start:]

BTN = (
    '<a href="{href}" style="position: absolute; left: 16px; right: 16px; top: 652px; height: 56px; display: flex; '
    "align-items: center; justify-content: center; gap: 8px; border-radius: 28px; background: #fdf7f9; "
    f'color: {INK}; text-decoration: none; font-size: 16px; line-height: 20px; font-weight: 600">{{icon}}{{label}}</a>\n'
)
ICON_TRY = (
    '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    f'stroke: {INK}; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><circle cx="10" cy="5" r="2.2"></circle>'
    '<path d="M6.5 21l1.2-8.5h4.6L13.5 21M7.7 12.5 5.5 9.5M12.3 12.5l2.2-3"></path><path d="M18.5 3v4M16.5 5h4"></path></svg>'
)
ICON_BELL = (
    '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    f'stroke: {INK}; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z"></path>'
    '<path d="M10 20.5a2 2 0 0 0 4 0"></path></svg>'
)
HEART_SM = (
    '<svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: #a8425f">'
    '<path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"></path></svg>'
)


def tile(blob, alt, tag, saved, style):
    icon = HEART_SM if saved else ""
    return (
        f'<div style="position: relative; {style} border-radius: 14px; overflow: hidden; background: #ffffff">'
        f'<img src="/_blob/{blob}" alt="{alt}" style="position: absolute; left: 10px; top: 10px; right: 10px; bottom: 36px; '
        'width: calc(100% - 20px); height: calc(100% - 46px); object-fit: contain">'
        '<span style="position: absolute; left: 8px; bottom: 8px; height: 24px; display: flex; align-items: center; gap: 4px; '
        f'padding: 0 8px; border-radius: 12px; background: rgba(253,247,249,.94); box-shadow: inset 0 0 0 1px rgba(39,33,40,.08); '
        f'font-size: 12px; line-height: 16px; font-weight: 600; color: {INK}">{icon}{tag}</span></div>'
    )


# ── 13т FeedLookCard ───────────────────────────────────────────────────────────────────────────
# По `ShopLookCardView`: день и погода, заголовок по составу (`shop_look_card.card_title`), коллаж
# с метками происхождения (три вещи — высокая справа), одна кнопка. Цен нет: про сочетание.
collage = (
    '<div style="position: absolute; left: 16px; right: 16px; top: 214px; height: 422px; box-sizing: border-box; '
    'padding: 10px; border-radius: 24px; background: #fdf7f9; display: flex; gap: 10px">'
    '<div style="flex: 1; display: flex; flex-direction: column; gap: 10px">'
    + tile("aec13ef396dd34d8dacf9bbb2f28c982", "Твой джемпер", "твой", False, "flex: 1;")
    + tile("1e104e1494ce2853a20adb6dba7f4ca0", "Кеды из сохранённых", "из сохранённых", True, "flex: 1;")
    + '</div><div style="flex: 1; display: flex">'
    + tile("70617f69710708fa7db9cfaf55894d94", "Джинсы из сохранённых", "из сохранённых", True, "flex: 1;")
    + "</div></div>\n"
)
look = (
    '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px; background: #141113"></div>\n'
    '<div style="position: absolute; left: 16px; right: 16px; top: 112px; display: flex; justify-content: space-between; '
    'font-size: 13px; line-height: 18px; font-weight: 600; color: rgba(255,255,255,.66)"><span>Собрали образ на четверг</span><span>+12°</span></div>\n'
    '<b style="position: absolute; left: 16px; right: 16px; top: 136px; display: block; font-size: 26px; line-height: 31px; '
    'font-weight: 700; letter-spacing: -0.02em; text-wrap: balance">Твой джемпер и две вещи из сохранённых</b>\n'
    + collage
    + BTN.format(href="LookCardShop.dc.html", icon=ICON_TRY, label="Примерить образ")
)
s = with_title(SHELL_HEAD + look + SHELL_TAIL, "Лента: вставка «Собрали образ»")
wr("FeedLookCard.dc.html", s)

# ── 13у FeedPushAsk ────────────────────────────────────────────────────────────────────────────
# По `ShopPushAskCard` (вариант `ask`): фото той вещи, на сердце которой встала просьба, метка
# «Только что сохранила», обещание и одна кнопка. «Не сейчас» — просто листнуть дальше.
ask = (
    '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 600px; overflow: hidden; background: #141113">'
    '<img src="img/ff-dress.jpg" alt="Платье миди А-силуэта, Finn Flare" style="width: 100%; height: 100%; object-fit: cover; '
    'object-position: 50% 0%; display: block">'
    '<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 260px; '
    'background: linear-gradient(to bottom, rgba(20,17,19,0), #141113)"></div></div>\n'
    '<div style="position: absolute; left: 16px; right: 16px; bottom: 208px; display: flex; flex-direction: column; gap: 10px">'
    # Метка у заголовка, а не под шапкой: метка, обещание и кнопка читаются одним блоком, кадр чистый.
    '<span style="align-self: flex-start; height: 30px; display: flex; align-items: center; gap: 6px; margin-bottom: 2px; '
    'padding: 0 12px; border-radius: 15px; background: #a8425f; color: #ffffff; font-size: 13px; line-height: 18px; font-weight: 600">'
    '<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: #ffffff">'
    '<path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"></path></svg>'
    "Только что сохранила</span>"
    '<b style="display: block; font-size: 26px; line-height: 31px; font-weight: 700; letter-spacing: -0.02em; text-wrap: balance">'
    "Скажем, когда подешевеет</b>"
    '<span style="display: block; font-size: 16px; line-height: 22px; color: rgba(255,255,255,.82); text-wrap: pretty">'
    "Напишем, если вещь из сохранённых станет дешевле или пропадёт из продажи.</span></div>\n"
    + BTN.format(href="Feed.dc.html", icon=ICON_BELL, label="Включить")
)
s = with_title(SHELL_HEAD + ask + SHELL_TAIL, "Лента: вставка «Включить уведомления»")
wr("FeedPushAsk.dc.html", s)

# ── Подпись подбора без города ─────────────────────────────────────────────────────────────────
for f, old, new in (
    ("Wardrobe.dc.html", ">Подобрали в магазинах Казани<", ">Подобрали в магазинах<"),
    ("LookCard.dc.html", ">в магазинах Казани<", ">в магазинах<"),
    ("TodayScroll.dc.html", ">в магазинах Казани<", ">в магазинах<"),
    ("TodayEvent.dc.html", ">в магазинах Казани<", ">в магазинах<"),
):
    wr(f, sub(rd(f), old, new, name=f))

# ── Доска «Магазины: лента»: две колонки справа и описания ─────────────────────────────────────
NEW = {
    # файл: (заголовок, x, y, описание: что видит, зачем, дальше)
    "FeedSavedFirst.dc.html": (
        "13г′ · Первое сердце", 3750, 19228, "Первое сердце",
        "«Нравится» залито, рядом на 2 секунды подпись «В Шкафу, в «Из магазинов»». Один раз за всё время.",
        "Полки сохранённого в ленте нет: без подписи непонятно, куда ушла вещь (ux 20.10, решение владельца).",
        "Подпись гаснет сама. Дальше сердце отвечает только заливкой, как на 13г.",
    ),
    "FeedDismiss.dc.html": (
        "13с · Не моё", 4500, 19228, "Не моё",
        "Крестик залит, лента сама листает к следующей вещи. В первый раз у крестика подпись «Больше не покажу», лента листает после неё.",
        "Крестик значит твёрдое «не моё» и весит больше любого пролистывания. Подпись объясняет, что это не «закрыть».",
        "Листнула назад: вещь на месте с залитым крестиком, повторный тап возвращает её в ленту.",
    ),
    "FeedLookCard.dc.html": (
        "13т · Вставка: собрали образ", 3000, 21636, "Собрали образ",
        "Вставка на весь экран: «Собрали образ на четверг», заголовок по составу, коллаж с метками «твой», «из сохранённых» и одна кнопка «Примерить образ».",
        "Образ из её вещей и сохранённого прямо в ленте (вставка остаётся, решение 20.10). Цен нет: карточка про сочетание.",
        "«Примерить образ»: вещи и образ ложатся в Шкаф, дальше примерка образа. Листнула дальше: пропуск, без сигнала.",
    ),
    "FeedPushAsk.dc.html": (
        "13у · Вставка: включить уведомления", 3750, 21636, "Включить уведомления",
        "Вещь, которую только что сохранила, «Скажем, когда подешевеет» и одна кнопка «Включить». Выключены в телефоне: колокольчик и «Открыть настройки».",
        "Просьба на 3-м, 9-м и 15-м сердце (решение 20.10). Обещание привязано к вещи в руках, а не к «уведомлениям» вообще.",
        "«Включить»: системный запрос. Листнула дальше: «не сейчас», без сигнала.",
    ),
}
FLOW_X, FLOW_Y = -120, 17724
CARD = (
    '<div style="position: absolute; left: {left}px; top: {top}px; width: 300px; box-sizing: border-box; padding: 16px 18px 18px; '
    'background: #fdf7f9; border-radius: 16px; color: #272128"><b style="display: block; font-size: 18px; line-height: 24px">{name}</b>'
    + "".join(
        '<p style="margin: 10px 0 0; font-size: 15px; line-height: 21px"><span style="display: block; font-size: 12px; '
        f'line-height: 16px; font-weight: 700; color: #9b3a57">{h}</span>{{{k}}}</p>'
        for h, k in (("Что видит", "see"), ("Зачем", "why"), ("Дальше", "next"))
    )
    + "</div>\n"
)
s = rd("FlowFeed.dc.html")
s = sub(s, "width: 3954px; height: 4896px", "width: 5454px; height: 4896px", name="FlowFeed")
s = sub(s, ">Особые случаи<", ">Особые случаи и вставки<", name="FlowFeed")
s = sub(
    s,
    "Квадратный пэкшот целиком, на цвете своего фона во весь экран.",
    "Квадратный пэкшот целиком, на цвете своего фона во весь экран. Фон светлый: шапка, бренд, название и подпись тёмные, плашка плотнее, иначе не читается (20.10).",
    name="FlowFeed",
)
for f, (_t, x, y, name, see, why, nxt) in NEW.items():
    if f">{name}</b>" in s:
        continue
    card = CARD.format(left=x - FLOW_X + 414, top=y - FLOW_Y + 16, name=name, see=see, why=why, next=nxt)
    s = s.replace("</div>\n</x-dc>", card + "</div>\n</x-dc>", 1)
wr("FlowFeed.dc.html", s)

c = json.load(open(os.path.join(root, "canvas.json"), encoding="utf-8"))
c["boards"]["FlowFeed.dc.html"]["w"] = 5454
after = {
    "FeedSavedFirst.dc.html": "FeedSaved.dc.html",
    "FeedDismiss.dc.html": "FeedSavedFirst.dc.html",
    "FeedLookCard.dc.html": "FeedOffline.dc.html",
    "FeedPushAsk.dc.html": "FeedLookCard.dc.html",
}
for f, (title, x, y, *_rest) in NEW.items():
    c["boards"][f] = {"h": 844, "is_interactive": True, "title": title, "w": 390, "x": x, "y": y}
    if f not in c["order"]:
        c["order"].insert(c["order"].index(after[f]) + 1, f)
with open(os.path.join(root, "canvas.json"), "w", encoding="utf-8") as fh:
    json.dump(c, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
print("ok")
