"""Волна 6, 23.10: «Доступ на 30 дней» до кода (`24-wave6-spec.md` шаг 3, бриф impeccable 3.7 подтверждён
владельцем 23.10). Новый раздел холста «Доступ на 30 дней: состояния» под таблицами, рамка `FlowAccess`.
Чужие артборды не трогаем: стена, профиль и лента — копии своих экранов с правкой на месте.

Решения брифа: на A1 и I1 сверху её образ на ней; на A1 две строки-выбора, отмеченная — рамкой, одна залитая
кнопка; на iOS ни цен, ни тарифов, ни слов про оплату; на стене кнопка доступа главная (светлая), «Снять свою
вещь» — полупрозрачная; плашка конца срока — стеклянная строка, как напоминание про пуши; в ленте 2.0 шторки
примерки нет, поэтому ноль — тост с действием, а остаток примерок — в карточке «Доступ» профиля.

Запуск из `canvas-src/`: `python3 tools/build_wave6_access.py swapnew`. Идемпотентен.
"""

import json
import os
import re
import sys

root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else "swapnew", "project")
INK, MUTED, LINE, SURF, ROSE, BG = "#272128", "#6b5e64", "#e6d6dc", "#fdf7f9", "#9b3a57", "#f4ebef"
HER = "/_blob/3dabc10d9ef8d613548a5db428c94e77"  # её образ на ней (тот же кадр, что на «Сегодня»)


def rd(name):
    return open(os.path.join(root, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


HEAD = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600;700&amp;family=Unbounded:wght@700;800&amp;display=swap">
<style>
body{{margin:0}}
a{{color:#9b3a57}}a:hover{{color:#7d2c45}}
.ac-spin{{animation:ac-spin 900ms linear infinite}}
@keyframes ac-spin{{to{{transform:rotate(360deg)}}}}
@media (prefers-reduced-motion: reduce){{.ac-spin{{animation:none}}}}
</style>
</helmet>
"""
TAIL = """</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":{w},"height":{h}}}}}'>
class Component extends DCLogic {{
  renderVals() {{
    return {{}};
  }}
}}
</script>
</body>
</html>
"""


def retitle(s, title):
    return re.sub(r"<title>.*?</title>", f"<title>{title}</title>", s, count=1)


def screen(title, body, bg=BG):
    """Каркас `Screen`: поля 54/24/34, бумага приложения."""
    return (
        HEAD.format(title=title)
        + '<div style="position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 34px; '
        f"display: flex; flex-direction: column; background: {bg}; color: {INK}; font-family: 'Golos Text', system-ui, "
        'sans-serif; overflow: hidden">\n'
        + body
        + "\n</div>\n"
        + TAIL.format(w=390, h=844)
    )


def navbar(title, back):
    """Шапка `Screen`: «‹» и заголовок 21/26 одной строкой (как M10⁰ в v101)."""
    return (
        '<div style="position: relative; flex: none; display: flex; align-items: center; gap: 8px; '
        f'padding: 12px 0; margin-left: -4px; color: {INK}"><a href="{back}" aria-label="Назад" '
        'style="flex: none; width: 24px; height: 32px; display: flex; align-items: center; color: inherit">'
        '<span aria-hidden="true" style="width: 10px; height: 10px; margin-left: 2px; box-sizing: border-box; '
        'border-bottom: 2.5px solid currentColor; border-left: 2.5px solid currentColor; transform: rotate(45deg)">'
        "</span></a><h1 style=\"margin: 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; "
        f'letter-spacing: -0.6px; font-size: 21px; line-height: 26px; white-space: nowrap; color: inherit">{title}</h1></div>'
    )


SPINNER = (
    '<svg class="ac-spin" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; '
    'stroke: #ffffff; stroke-width: 2.4; stroke-linecap: round"><path d="M12 3a9 9 0 1 1-9 9"></path></svg>'
)
PLANE = (
    '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; '
    'stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M21.5 3.5 2.8 10.7c-.9.4-.9 1.6 0 1.9l4.6 '
    '1.6 1.8 5.6c.3.8 1.3 1 1.9.4l2.6-2.5 4.6 3.4c.7.5 1.7.1 1.9-.7L23 4.9c.2-.9-.7-1.7-1.5-1.4Z"></path>'
    '<path d="m7.4 14.2 10-7.2"></path></svg>'
)


def app_btn(text, href, ghost=False, loading=False, icon=""):
    """`Button` приложения: основная — графит 54, радиус 13; обводка — 1,5 primaryDeep."""
    look = (
        f"background: transparent; box-shadow: inset 0 0 0 1.5px {ROSE}; color: {ROSE}"
        if ghost
        else "background: #232323; color: #ffffff"
    )
    lead = SPINNER if loading else (icon.format(c="#ffffff") if icon else "")
    extra = ' aria-busy="true"' if loading else ""
    return (
        f'<a href="{href}"{extra} style="flex: none; min-height: 54px; display: flex; align-items: center; '
        "justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; font-size: 16px; "
        f'font-weight: 600; {look}">{lead}{text}</a>'
    )


def fine(text):
    return (
        f'<p style="margin: 10px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: {MUTED}; '
        f'text-wrap: balance">{text}</p>'
    )


# ── A1: Android, экран оплаты ────────────────────────────────────────────────────────────────

# Зеркало `access.PLAN_INCLUDES` (коротко, число первым — владелец 23.10).
BASIC = [
    "Около 10 новых образов на твоём фото",
    "4 примерки",
    "60 ответов Нити",
    "1 видео образа недели",
    "1 пересборка мудборда в неделю",
]
PRO = [
    "Около 16 новых образов на твоём фото",
    "10 примерок",
    "Примерка целого образа из магазина",
    "До 60 ответов Нити в день",
    "Видео образа недели по субботам",
    "3 пересборки мудборда в неделю",
    "Твои образы первыми в очереди",
]
TERMS = 'Автопродления нет: через 30 дней предложу продлить. Оплата на странице ЮKassa. <a href="ProfileDocs.dc.html">Условия</a>'


def dot(on, off=False):
    if off:
        return '<span aria-hidden="true" style="flex: none; width: 22px; height: 22px"></span>'
    ring = f"border: 7px solid {INK}; background: {SURF}" if on else "border: 1.5px solid #b9aab1"
    return (
        f'<span aria-hidden="true" style="flex: none; width: 22px; height: 22px; box-sizing: border-box; '
        f'border-radius: 11px; {ring}"></span>'
    )


def plan(name, price, sub, lines, on=False, note="", off=False):
    """Строка-выбор тарифа: точка, имя и цена, срок, что входит. Отмеченная — бумага и рамка ink."""
    frame = (
        f"background: {SURF}; box-shadow: inset 0 0 0 1.5px {INK}"
        if on
        else f"background: transparent; box-shadow: inset 0 0 0 1px {LINE}"
    )
    items = "".join(
        f'<li style="margin-top: 3px; display: flex; gap: 8px"><span style="color: {MUTED}">•</span>'
        f"<span>{t}</span></li>"
        for t in lines
    )
    tail = (
        f'<p style="margin: 8px 0 0 34px; font-size: 13px; line-height: 18px; font-weight: 600; color: {ROSE}">{note}</p>'
        if note
        else ""
    )
    role = 'aria-disabled="true"' if off else f'role="radio" aria-checked="{str(on).lower()}"'
    fade = "; opacity: .55" if off else ""
    price_html = (
        f'<span style="font-size: 17px; line-height: 22px; font-weight: 700">{price}</span>' if price else ""
    )
    return (
        f'<div {role} style="flex: none; padding: 13px 16px 14px; border-radius: 16px; {frame}{fade}">'
        f'<div style="display: flex; align-items: center; gap: 12px">{dot(on, off)}'
        f'<b style="flex: 1; font-size: 17px; line-height: 22px">{name}</b>{price_html}</div>'
        f'<span style="display: block; margin: 1px 0 0 34px; font-size: 13px; line-height: 18px; color: {MUTED}">{sub}</span>'
        f'<ul style="margin: 5px 0 0 34px; padding: 0; list-style: none; font-size: 14px; line-height: 19px">{items}</ul>'
        f"{tail}</div>"
    )


def pack(text, price, on=False, first=False):
    sep = "" if first else f"border-top: 1px solid {LINE}; "
    return (
        f'<div role="radio" aria-checked="{str(on).lower()}" style="display: flex; align-items: center; gap: 12px; '
        f'min-height: 48px; {sep}font-size: 15px; line-height: 20px">{dot(on)}<span style="flex: 1">{text}</span>'
        f'<b style="font-size: 15px">{price}</b></div>'
    )


def intro(title, text):
    """Её образ на ней небольшим кадром и одна строка про её доступ."""
    return (
        '<div style="flex: none; display: flex; gap: 14px; align-items: center; margin-top: 4px">'
        f'<img src="{HER}" alt="Ты в образе" style="flex: none; width: 72px; height: 96px; border-radius: 14px; '
        'object-fit: cover; object-position: 50% 18%; background: #ece0e5">'
        f'<span style="flex: 1; display: flex; flex-direction: column; gap: 3px"><b style="font-size: 16px; '
        f'line-height: 21px">{title}</b><span style="font-size: 14px; line-height: 19px; color: {MUTED}; '
        f'text-wrap: pretty">{text}</span></span></div>'
    )


def pay(title, rows, bottom, head="Доступ на 30 дней", back="TodayWall.dc.html"):
    body = (
        navbar(head, back)
        + intro(*title)
        + '<div role="radiogroup" aria-label="Тариф" style="flex: none; margin-top: 16px; display: flex; '
        f'flex-direction: column; gap: 10px">{rows}</div>'
        + '<div style="flex: 1"></div>'
        + bottom
    )
    return body


FREE = ("Сейчас бесплатный доступ", "Образ на тебе каждое утро есть в Basic и Pro.")


def a1():
    rows = plan("Basic", "399 ₽", "30 дней", BASIC, on=True) + plan("Pro", "699 ₽", "30 дней", PRO)
    return screen("Доступ: экран оплаты", pay(FREE, rows, app_btn("Оплатить 399 ₽", "AccPayCheck.dc.html") + fine(TERMS)))


def a1_upgrade():
    rows = plan(
        "Basic вперёд", "399 ₽", "с 12 ноября по 12 декабря", ["Ещё 30 дней того же, ничего не сгорит"]
    ) + plan("Pro", "699 ₽", "30 дней, с сегодня", PRO, on=True, note="Оставшиеся дни Basic пересчитаю в дни Pro")
    return screen(
        "Доступ: сейчас Basic",
        pay(
            ("Сейчас Basic до 12 ноября", "Можно продлить вперёд или перейти на Pro."),
            rows,
            app_btn("Перейти на Pro · 699 ₽", "AccPayCheck.dc.html") + fine(TERMS),
            back="Profile.dc.html",
        ),
    )


def a1_pro():
    rows = plan("Pro вперёд", "699 ₽", "с 12 ноября по 12 декабря", PRO, on=True)
    return screen(
        "Доступ: сейчас Pro",
        pay(
            ("Сейчас Pro до 12 ноября", "Продлишь сейчас, и новый срок начнётся после этого."),
            rows,
            app_btn("Продлить Pro · 699 ₽", "AccPayCheck.dc.html") + fine(TERMS),
            back="Profile.dc.html",
        ),
    )


def a1_ahead():
    rows = plan(
        "Basic вперёд", "", "с 12 ноября по 12 декабря", ["Оплачено до 12 декабря"], off=True
    ) + plan(
        "Pro",
        "699 ₽",
        "30 дней, с сегодня",
        PRO,
        on=True,
        note="Оставшиеся дни Basic, и оплаченные вперёд тоже, пересчитаю в дни Pro",
    )
    return screen(
        "Доступ: следующий срок оплачен",
        pay(
            ("Basic до 12 ноября, потом до 12 декабря", "Следующий срок уже оплачен. Перейти на Pro можно."),
            rows,
            app_btn("Перейти на Pro · 699 ₽", "AccPayCheck.dc.html") + fine(TERMS),
            back="Profile.dc.html",
        ),
    )


def a1_tryon():
    rows = (
        plan("Pro", "699 ₽", "30 дней, с сегодня", PRO, on=True, note="Оставшиеся дни Basic пересчитаю в дни Pro")
        + f'<span style="margin: 6px 0 -4px 2px; font-size: 13px; line-height: 18px; font-weight: 600; color: {MUTED}">'
        "Или пакет примерок</span>"
        + '<div role="radiogroup" aria-label="Пакет" style="padding: 0 16px; border-radius: 16px; '
        f'box-shadow: inset 0 0 0 1px {LINE}">'
        + pack("1 примерка", "49 ₽", first=True)
        + pack("10 примерок", "249 ₽")
        + "</div>"
    )
    return screen(
        "Доступ: примерки кончились",
        pay(
            ("Примерки до 12 ноября кончились", "Сейчас Basic. В Pro примерок больше, или возьми пакет."),
            rows,
            app_btn("Перейти на Pro · 699 ₽", "AccPayCheck.dc.html") + fine(TERMS),
            head="Ещё примерки",
            back="AccTryonOut.dc.html",
        ),
    )


def a1_check():
    rows = plan("Basic", "399 ₽", "30 дней", BASIC, on=True) + plan("Pro", "699 ₽", "30 дней", PRO)
    rows = f'<div style="display: flex; flex-direction: column; gap: 10px; opacity: .5">{rows}</div>'
    return screen(
        "Доступ: проверяю оплату",
        pay(FREE, rows, app_btn("Проверяю оплату", "AccPayLate.dc.html", loading=True) + fine(TERMS)),
    )


def a1_late():
    rows = plan("Basic", "399 ₽", "30 дней", BASIC, on=True) + plan("Pro", "699 ₽", "30 дней", PRO)
    rows = f'<div style="display: flex; flex-direction: column; gap: 10px; opacity: .5">{rows}</div>'
    bottom = (
        '<div role="status" style="flex: none; padding: 12px 14px; border-radius: 14px; background: #ece0e5">'
        '<b style="display: block; font-size: 15px; line-height: 20px">Оплата ещё не дошла</b>'
        f'<span style="display: block; margin-top: 2px; font-size: 14px; line-height: 19px; color: {MUTED}">'
        "Если деньги списались, доступ включится сам. Второй раз платить не нужно.</span></div>"
        '<div style="height: 12px"></div>'
        + app_btn("Проверить ещё раз", "AccPayCheck.dc.html", ghost=True)
        + '<a href="Profile.dc.html" style="align-self: center; min-height: 44px; display: flex; align-items: center; '
        f'font-size: 15px; font-weight: 600; color: {MUTED}; text-decoration: none">Написать нам</a>'
    )
    return screen("Доступ: оплата ещё не дошла", pay(FREE, rows, bottom))


# ── «Сегодня»: стена, накануне, конец срока, тост ────────────────────────────────────────────

ASK_LABEL = (
    '<p style="margin: 20px 0 0; font-size: 17px; line-height: 22px; font-weight: 600">Как тебе?</p>'
)


def no_ask(html):
    """«Как тебе?» над реакциями владелец убрал 23.10 (по симулятору) — в производных артбордах тоже."""
    return html.replace(ASK_LABEL, "").replace(
        'gap: 10px; margin-top: 12px"><a href="TodayNotQuite',
        'gap: 10px; margin-top: 20px"><a href="TodayNotQuite',
    )


TODAY = no_ask(rd("Today.dc.html"))
FLAT = no_ask(rd("TodayFlat.dc.html"))
SECTION_RE = re.compile(r'<section aria-label="Образ на сегодня".*?</section>', re.S)
SECTION_OPEN = (
    '<section aria-label="Образ на сегодня" style="position: absolute; left: 24px; right: 24px; bottom: 212px; '
    'display: flex; flex-direction: column; color: #ffffff">'
)
H1 = (
    "<h1 style=\"margin: 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; "
    "letter-spacing: -0.02em; font-size: 30px; line-height: 34px; text-wrap: balance; "
    'text-shadow: 0 1px 8px rgba(0,0,0,.35)">{t}</h1>'
)
BODY = (
    '<p style="margin: 6px 0 0; font-size: 14px; line-height: 20px; color: rgba(255,255,255,.86); '
    'text-wrap: pretty">{t}</p>'
)
KICKER = (
    '<span style="margin-bottom: 6px; font-size: 13px; line-height: 18px; font-weight: 600; '
    'text-shadow: 0 1px 8px rgba(0,0,0,.45)">{t}</span>'
)
CAMERA = (
    '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: #ffffff; '
    'stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><path d="M4 8h3l1.5-2h7L17 8h3v11H4Z"></path>'
    '<circle cx="12" cy="13" r="3.5"></circle></svg>'
)
CLOSE = (
    '<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; '
    'stroke-width: 2.2; stroke-linecap: round"><path d="M6 6l12 12M18 6L6 18"></path></svg>'
)


def light_btn(text, href, top=20):
    """`lightBtn` «Сегодня»: бумага, ink, 56, радиус 13 — главное действие на кадре."""
    return (
        f'<a href="{href}" style="margin-top: {top}px; height: 56px; display: flex; align-items: center; '
        f"justify-content: center; gap: 8px; border-radius: 13px; background: {SURF}; color: {INK}; "
        f'text-decoration: none; font-size: 16px; font-weight: 600">{text}</a>'
    )


def wall_actions(cta, cta_href):
    """Стена: доступ — светлая во всю ширину; «Снять свою вещь» — стекло с камерой; «Не сейчас» — ссылка."""
    return (
        light_btn(cta, cta_href)
        + '<div style="margin-top: 10px; display: flex; align-items: center; gap: 12px">'
        '<a href="AddSheet.dc.html" style="flex: 1; height: 56px; display: flex; align-items: center; '
        "justify-content: center; gap: 8px; box-sizing: border-box; border-radius: 13px; "
        "background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; "
        f'text-decoration: none; font-size: 15px; font-weight: 600">{CAMERA}Снять свою вещь</a>'
        '<a href="Today.dc.html" style="min-height: 44px; display: flex; align-items: center; padding: 0 4px; '
        'color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 600">Не сейчас</a></div>'
    )


def wall_strip(s):
    """Полоса стены: «Образ на сегодня ›», вещи без обводки (ringed = !wallHero)."""
    s = s.replace("box-shadow: 0 0 0 2px #f4ebef, 0 0 0 4px #272128; ", "")
    s = s.replace("Что на тебе ›", "Образ на сегодня ›")
    return s.replace('aria-label="Что на тебе: ', 'aria-label="Образ на сегодня: ')


def today_with(title, section_inner, strip_wall=False, extra_top=""):
    s = retitle(TODAY, title)
    s = SECTION_RE.sub(lambda _: SECTION_OPEN + section_inner + "</section>", s, count=1)
    if strip_wall:
        s = wall_strip(s)
    if extra_top:
        anchor = '<a href="Profile.dc.html" aria-label="Профиль"'
        assert anchor in s
        s = s.replace(anchor, extra_top + anchor, 1)
    return s


WALL_TEXT = "Образ на сегодня собран вещами, он внизу. Сними свою вещь, и я снова примерю образ на тебе."


def wall(ios=False):
    cta, href = (
        ("Образы на тебе в Telegram", "AccIosSent.dc.html")
        if ios
        else ("Каждое утро на тебе: Basic", "AccPay.dc.html")
    )
    inner = (
        KICKER.format(t="Ты выбрала его 15 октября")
        + H1.format(t="Из любимых")
        + BODY.format(t=WALL_TEXT)
        + wall_actions(cta, href)
    )
    return today_with("Сегодня: стена, iOS" if ios else "Сегодня: стена, Android", inner, strip_wall=True)


def wall_flat():
    """Стена без кадра (образ вещами): под реакциями одна строка — доступ (владелец 23.10)."""
    s = retitle(FLAT, "Сегодня: стена без кадра, iOS")
    sec = SECTION_RE.search(s).group(0)
    old = "Сегодня без примерки на тебе. Вот образ по вещам: пальто сверху, свитер под него."
    assert old in sec
    link = (
        '<a href="AccIosSent.dc.html" style="margin-top: 4px; min-height: 44px; display: flex; '
        "align-items: center; color: #ffffff; text-decoration: none; font-size: 14px; "
        'font-weight: 600">Образы на тебе в Telegram ›</a>'
    )
    new = sec.replace(old, "Образ вещами. Сухо и +8: пуховик сверху.")
    new = new[: -len("</section>")] + link + "</section>"
    return s.replace(sec, new)


def ended():
    inner = (
        KICKER.format(t="Ты выбрала его 15 октября")
        + H1.format(t="Из любимых")
        + BODY.format(t="Доступ Basic закончился. Образ на сегодня собран вещами, он внизу. Шкаф и любимые на месте.")
        + wall_actions("Продлить Basic", "AccPay.dc.html")
    )
    return today_with("Сегодня: доступ закончился", inner, strip_wall=True)


def day_section(hint=""):
    """Обычное утро 9б как есть, с необязательной строкой под реакциями."""
    sec = SECTION_RE.search(TODAY).group(0)
    inner = sec[sec.index(">") + 1 : -len("</section>")]
    return inner + hint


def hint_line():
    return (
        '<a href="AccPay.dc.html" style="margin-top: 8px; display: flex; align-items: center; gap: 8px; '
        'text-decoration: none; color: #ffffff"><span style="flex: 1; font-size: 13px; line-height: 18px; '
        'color: rgba(255,255,255,.86)">Завтра образ соберу вещами. На тебе каждое утро: Basic ›</span>'
        '<span role="button" aria-label="Не сейчас" style="width: 44px; height: 44px; margin-right: -12px; display: flex; '
        f'align-items: center; justify-content: center; color: rgba(255,255,255,.8)">{CLOSE}</span></a>'
    )


def glass_row(text, action, href):
    """Стеклянная строка под датой — как напоминание про пуши (П4)."""
    return (
        '<div style="position: absolute; left: 24px; right: 24px; top: 112px; z-index: 3; display: flex; '
        "align-items: center; gap: 10px; min-height: 44px; padding: 0 6px 0 14px; border-radius: 14px; "
        'background: rgba(20,17,19,.45); box-shadow: inset 0 0 0 1px rgba(255,255,255,.18); color: #ffffff">'
        f'<span style="flex: 1; font-size: 14px; line-height: 18px">{text}</span>'
        f'<a href="{href}" style="display: flex; align-items: center; height: 36px; padding: 0 12px; border-radius: 10px; '
        f'background: rgba(255,255,255,.92); color: {INK}; text-decoration: none; font-size: 14px; font-weight: 600">'
        f"{action}</a>"
        '<a href="Today.dc.html" aria-label="Скрыть до завтра" style="width: 36px; height: 36px; display: flex; '
        f'align-items: center; justify-content: center; color: rgba(255,255,255,.8)">{CLOSE}</a></div>'
    )


def toast(text, href=None, top=62):
    """`AppToast`: сверху, ink; с действием — primaryDeep."""
    bg = ROSE if href else INK
    tag = (
        f'<a href="{href}" style="text-decoration: none; ' if href else '<span style="'
    ) + (
        f"display: block; padding: 12px 16px 12px 18px; border-radius: 20px; background: {bg}; color: #ffffff; "
        "font-size: 14px; line-height: 19px; font-weight: 500; text-align: center; "
        f'box-shadow: 0 2px 6px rgba(44,42,38,.06), 0 24px 50px -20px rgba(124,51,80,.28)">{text}'
        + ("</a>" if href else "</span>")
    )
    return (
        f'<div role="status" style="position: absolute; left: 24px; right: 24px; top: {top}px; z-index: 30; '
        f'display: flex; justify-content: center">{tag}</div>'
    )


def with_overlay(s, title, overlay):
    s = retitle(s, title)
    return s.replace("\n</div>\n</x-dc>", overlay + "\n</div>\n</x-dc>", 1)


# ── Профиль: карточка «Доступ» ───────────────────────────────────────────────────────────────

PROFILE = rd("Profile.dc.html")
TOGGLE = '<div style="display: flex; align-items: center; gap: 12px; margin-top: 12px; padding: 12px 14px; background: #fdf7f9'
CHEV = (
    f'<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {MUTED}; '
    'stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"></path></svg>'
)


def access_card(title, sub, action, href):
    act = f'<span style="font-size: 15px; font-weight: 600; color: {ROSE}">{action}</span>' if action else ""
    return (
        f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; margin-top: 12px; padding: 12px 10px 12px 14px; '
        f"background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; text-decoration: none; color: {INK}\">"
        '<span style="flex: 1; display: flex; flex-direction: column; gap: 2px">'
        f'<b style="font-size: 15px; line-height: 20px">{title}</b>'
        f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">{sub}</span></span>{act}{CHEV}</a>'
    )


def profile(card, title):
    assert PROFILE.count(TOGGLE) == 1
    return retitle(PROFILE.replace(TOGGLE, card + TOGGLE, 1), title)


# ── Лента: тост «примерки кончились» ─────────────────────────────────────────────────────────

FEED = rd("FeedTryOnDone.dc.html")


# ── Бот в Telegram ───────────────────────────────────────────────────────────────────────────

TG_BG, TG_BTN = "#d9e3ec", "rgba(54,72,92,.42)"


def tg_bubble(text, time, buttons=()):
    btns = ""
    if buttons:
        rows = []
        for row in buttons:
            cells = "".join(
                f'<span style="flex: 1; height: 40px; display: flex; align-items: center; justify-content: center; '
                f"gap: 6px; border-radius: 10px; background: {TG_BTN}; color: #ffffff; font-size: 15px; "
                f'font-weight: 600">{label}</span>'
                for label in row
            )
            rows.append(f'<div style="display: flex; gap: 4px">{cells}</div>')
        btns = f'<div style="margin-top: 4px; display: flex; flex-direction: column; gap: 4px">{"".join(rows)}</div>'
    paras = "".join(
        f'<p style="margin: {0 if i == 0 else 8}px 0 0">{p.replace(chr(10), "<br>")}</p>'
        for i, p in enumerate(text.split("\n\n"))
    )
    return (
        '<div style="align-self: flex-start; max-width: 320px; display: flex; flex-direction: column">'
        '<div style="padding: 8px 12px 6px; border-radius: 16px 16px 16px 6px; background: #ffffff; color: #000000; '
        f'font-family: -apple-system, system-ui, sans-serif; font-size: 15px; line-height: 20px">{paras}'
        f'<span style="display: block; text-align: right; margin-top: 2px; font-size: 11px; line-height: 13px; '
        f'color: #8a96a3">{time}</span></div>{btns}</div>'
    )


def tg_day(text):
    return (
        '<span style="align-self: center; padding: 3px 10px; border-radius: 12px; background: rgba(54,72,92,.3); '
        f'color: #ffffff; font-family: -apple-system, system-ui, sans-serif; font-size: 13px; font-weight: 600">{text}</span>'
    )


def tg(title, messages):
    head = (
        '<div style="flex: none; height: 98px; box-sizing: border-box; padding: 50px 12px 0; display: flex; '
        "align-items: center; gap: 8px; background: rgba(247,247,247,.96); border-bottom: 1px solid #d6d6d6; "
        'font-family: -apple-system, system-ui, sans-serif">'
        '<span style="width: 70px; color: #007aff; font-size: 17px">‹ Чаты</span>'
        '<span style="flex: 1; display: flex; flex-direction: column; align-items: center"><b style="font-size: 16px; '
        'line-height: 20px; color: #000000">SWAP</b><span style="font-size: 13px; line-height: 16px; color: #8a8a8e">'
        "бот</span></span>"
        '<span style="width: 70px; display: flex; justify-content: flex-end"><span style="width: 36px; height: 36px; '
        f"border-radius: 18px; background: {INK}; color: {SURF}; display: flex; align-items: center; "
        "justify-content: center; font-family: Unbounded, 'Golos Text', sans-serif; font-weight: 800; "
        'font-size: 13px">S</span></span></div>'
    )
    feed = (
        f'<div style="flex: 1; min-height: 0; display: flex; flex-direction: column; justify-content: flex-end; gap: 8px; '
        f'padding: 12px 10px 16px; background: {TG_BG}">{"".join(messages)}</div>'
    )
    bar = (
        '<div style="flex: none; height: 84px; box-sizing: border-box; padding: 8px 12px 34px; display: flex; '
        'align-items: center; gap: 8px; background: rgba(247,247,247,.96); border-top: 1px solid #d6d6d6">'
        '<span style="flex: 1; height: 36px; border-radius: 18px; background: #ffffff; box-shadow: inset 0 0 0 1px #d6d6d6; '
        'display: flex; align-items: center; padding: 0 14px; color: #8a8a8e; font-family: -apple-system, system-ui, '
        'sans-serif; font-size: 16px">Сообщение</span></div>'
    )
    return (
        HEAD.format(title=title)
        + '<div style="position: relative; width: 390px; height: 844px; display: flex; flex-direction: column; '
        f'background: {TG_BG}; font-family: -apple-system, system-ui, sans-serif; overflow: hidden">\n'
        + head
        + feed
        + bar
        + "\n</div>\n"
        + TAIL.format(w=390, h=844)
    )


T1 = (
    "Аккаунт SWAP ***45, сейчас бесплатный тариф.\n\n<b>Basic на 30 дней, 399 ₽</b>\n"
    + "\n".join(f"• {t}" for t in BASIC)
    + "\n\n<b>Pro на 30 дней, 699 ₽</b>\n"
    + "\n".join(f"• {t}" for t in PRO)
    + '\n\nАвтопродления нет. Условия: <span style="color: #168acd">swapswap.ru/oferta</span>. Отписаться: '
    '<span style="color: #168acd">/stop</span>'
)
LINK_ICON = "↗"


def tg_offer():
    return tg(
        "Бот: пакеты после подключения",
        [
            tg_bubble("Готово, бот подключён к аккаунту ***45.", "10:41"),
            tg_bubble(T1, "10:41", [["Basic · 399 ₽", "Pro · 699 ₽"]]),
        ],
    )


def tg_pay():
    return tg(
        "Бот: оплата и «оплата прошла»",
        [
            tg_bubble(
                "Аккаунт SWAP ***45. Basic на 30 дней, 399 ₽. Оплата на странице ЮKassa, включу сразу после оплаты.",
                "10:42",
                [[f"Оплатить 399 ₽ {LINK_ICON}"]],
            ),
            tg_bubble("Оплата прошла. Basic до 12 ноября.", "10:44", [[f"Открыть SWAP {LINK_ICON}"]]),
        ],
    )


def tg_remind():
    return tg(
        "Бот: напоминания о конце срока",
        [
            tg_day("9 ноября"),
            tg_bubble("Доступ Basic до 12 ноября.", "11:00", [["Продлить"]]),
            tg_day("12 ноября"),
            tg_bubble("Доступ Basic закончился. Образ вещами, Шкаф и любимые на месте.", "11:00", [["Продлить"]]),
        ],
    )


# ── сборка ───────────────────────────────────────────────────────────────────────────────────

OUT = {
    # ряд 1 — Android, экран оплаты
    "AccPay.dc.html": a1(),
    "AccPayUpgrade.dc.html": a1_upgrade(),
    "AccPayPro.dc.html": a1_pro(),
    "AccPayAhead.dc.html": a1_ahead(),
    "AccPayTryon.dc.html": a1_tryon(),
    "AccPayCheck.dc.html": a1_check(),
    # ряд 2 — iOS, экран бота
    "AccIosSent.dc.html": with_overlay(
        wall(True), "iOS: сообщение уже в Telegram", toast("Сообщение уже в Telegram")
    ),
    "AccIosOff.dc.html": with_overlay(
        wall(True), "iOS: бот недоступен", toast("Бот сейчас недоступен. Загляни позже.")
    ),
    "AccWallFlat.dc.html": wall_flat(),
    "AccPayLate.dc.html": a1_late(),
    "AccGranted.dc.html": with_overlay(TODAY, "Сегодня: доступ включился", toast("Basic включён до 12 ноября")),
    # ряд 3 — «Сегодня» и лента
    "TodayWall.dc.html": wall(False),
    "AccWallIos.dc.html": wall(True),
    "AccWallHint.dc.html": today_with("Сегодня: накануне стены", day_section(hint_line())),
    "AccEnding.dc.html": today_with(
        "Сегодня: конец срока через 3 дня",
        day_section(),
        extra_top=glass_row("Basic до 12 ноября", "Продлить", "AccPayUpgrade.dc.html"),
    ),
    "AccEnded.dc.html": ended(),
    "AccTryonOut.dc.html": with_overlay(
        FEED,
        "Лента: примерки кончились",
        toast("Примерки кончились. Pro и пакеты ›", href="AccPayTryon.dc.html"),
    ),
    # ряд 4 — профиль и бот
    "AccProfile.dc.html": profile(
        access_card("Basic до 12 ноября", "Потом до 12 декабря · ещё 3 примерки", "", "AccPayAhead.dc.html"),
        "Профиль: доступ Basic, Android",
    ),
    "AccProfileIos.dc.html": profile(
        access_card("Бесплатный доступ", "Образы на тебе в Telegram", "", "AccIosSent.dc.html"),
        "Профиль: бесплатный доступ, iOS",
    ),
    "AccTgOffer.dc.html": tg_offer(),
    "AccTgPay.dc.html": tg_pay(),
    "AccTgRemind.dc.html": tg_remind(),
}

# Подписи артбордов и место в сетке: (колонка, ряд).
GRID = {
    "AccPay.dc.html": ("A1 · Доступ на 30 дней", 0, 0),
    "AccPayUpgrade.dc.html": ("A1′ · Сейчас Basic", 1, 0),
    "AccPayAhead.dc.html": ("A1″ · Следующий срок оплачен", 2, 0),
    "AccPayPro.dc.html": ("A1‴ · Сейчас Pro", 3, 0),
    "AccPayTryon.dc.html": ("A1⁗ · Примерки кончились", 4, 0),
    "AccPayCheck.dc.html": ("A1⁵ · Проверяю оплату", 5, 0),
    "AccIosSent.dc.html": ("I1 · iOS: сразу в Telegram", 0, 1),
    "AccIosOff.dc.html": ("I1′ · iOS: бот недоступен", 1, 1),
    "AccWallFlat.dc.html": ("W1″ · Стена без кадра", 2, 1),
    "AccPayLate.dc.html": ("A1⁶ · Оплата ещё не дошла", 3, 1),
    "AccGranted.dc.html": ("S1 · Доступ включился", 4, 1),
    "TodayWall.dc.html": ("W1 · Стена, Android", 0, 2),
    "AccWallIos.dc.html": ("W1′ · Стена, iOS", 1, 2),
    "AccWallHint.dc.html": ("W0 · Накануне стены", 2, 2),
    "AccEnding.dc.html": ("B1 · До конца 3 дня", 3, 2),
    "AccEnded.dc.html": ("E1 · Доступ закончился", 4, 2),
    "AccTryonOut.dc.html": ("C1 · Примерки кончились", 5, 2),
    "AccProfile.dc.html": ("P1 · Профиль: Basic", 0, 3),
    "AccProfileIos.dc.html": ("P1′ · Профиль: бесплатный, iOS", 1, 3),
    "AccTgOffer.dc.html": ("T1 · Бот: пакеты", 2, 3),
    "AccTgPay.dc.html": ("T2–T3 · Бот: оплата", 3, 3),
    "AccTgRemind.dc.html": ("T4–T5 · Бот: напоминания", 4, 3),
}

# Карточки справа от артборда: что видит / дальше — короткими пунктами.
CARDS = {
    "AccPay.dc.html": (
        "Экран оплаты, Android",
        ["Basic и Pro строками-выбором, цена и что входит", "Отмечен Basic", "«Оплатить 399 ₽», «Автопродления нет»"],
        ["ЮKassa во внешнем браузере", "Вернулась: A1⁵"],
    ),
    "AccPayUpgrade.dc.html": (
        "Сейчас Basic",
        ["Basic вперёд одной строкой", "Pro отмечен, пометка про пересчёт дней"],
        ["Pro начинается сейчас", "Остаток Basic уходит в дни Pro по цене"],
    ),
    "AccPayAhead.dc.html": (
        "Следующий срок оплачен",
        ["Basic вперёд бледный: «Оплачено до 12 декабря»", "Pro можно"],
        ["Второй срок вперёд: 409"],
    ),
    "AccPayPro.dc.html": (
        "Сейчас Pro",
        ["Только Pro вперёд с 12 ноября"],
        ["Встаёт после текущего, ничего не сгорает"],
    ),
    "AccPayTryon.dc.html": (
        "С примерки: кончились",
        ["«Ещё примерки», Pro отмечен", "Пакеты 1 за 49 ₽, 10 за 249 ₽"],
        ["Кнопка по выбору: Pro или пакет"],
    ),
    "AccPayCheck.dc.html": (
        "Проверяю оплату",
        ["Строки бледнеют, крутилка на кнопке", "Опрос раз в 3 с"],
        ["Дошла: экран закрылся, тост S1", "2 минуты без ответа: A1⁶"],
    ),
    "AccIosSent.dc.html": (
        "iOS: сразу в Telegram",
        ["Экрана нет, кнопка открывает чат с ботом", "Бот привязан: тост «Сообщение уже в Telegram»"],
        ["Не привязан: ссылка, после «подключён» T1", "Нет согласия: пишется нажатием", "Оплатила: тост S1"],
    ),
    "AccIosOff.dc.html": (
        "iOS: бот недоступен",
        ["Тост «Бот сейчас недоступен. Загляни позже.»"],
        ["Остаётся на «Сегодня»"],
    ),
    "AccWallFlat.dc.html": (
        "Стена без кадра",
        ["Образ вещами, реакции", "Одна строка доступа"],
        ["iOS: сразу в Telegram", "Android: A1"],
    ),
    "AccPayLate.dc.html": (
        "Оплата ещё не дошла",
        ["«Второй раз платить не нужно»", "Кнопки оплаты нет"],
        ["«Проверить ещё раз» или «Написать нам»"],
    ),
    "AccGranted.dc.html": (
        "Доступ включился",
        ["Тост «Basic включён до 12 ноября»", "Нет в приложении: пуш"],
        ["«Сегодня» перечитывает доступ"],
    ),
    "TodayWall.dc.html": (
        "Стена, Android",
        ["Любимый образ с датой", "Светлая «Каждое утро на тебе: Basic»", "Стекло «Снять свою вещь», «Не сейчас»"],
        ["Кнопка: A1", "«Не сейчас»: прячет на 3 дня"],
    ),
    "AccWallIos.dc.html": (
        "Стена, iOS",
        ["Кнопка «Образы на тебе в Telegram»"],
        ["Сразу в Telegram"],
    ),
    "AccWallHint.dc.html": (
        "Накануне стены",
        ["«Завтра образ соберу вещами…» под реакциями", "iOS: без хвоста про Basic"],
        ["Android: A1", "Крестик прячет"],
    ),
    "AccEnding.dc.html": (
        "До конца 3 дня",
        ["Стекло «Basic до 12 ноября», «Продлить»", "iOS: «Telegram-бот»"],
        ["Крестик: до завтра", "Следующий срок оплачен: строки нет"],
    ),
    "AccEnded.dc.html": (
        "Доступ закончился",
        ["Первое утро: «Доступ Basic закончился…»", "«Продлить Basic»"],
        ["Дальше обычная стена"],
    ),
    "AccTryonOut.dc.html": (
        "Примерки кончились",
        ["Тост «Примерки кончились. Pro и пакеты ›»", "iOS: «Telegram-бот ›»"],
        ["Android: A1⁗", "iOS: сразу в Telegram"],
    ),
    "AccProfile.dc.html": (
        "Профиль: доступ",
        ["«Basic до 12 ноября»", "«Потом до 12 декабря · ещё 3 примерки»"],
        ["Тап: A1"],
    ),
    "AccProfileIos.dc.html": (
        "Профиль: бесплатный, iOS",
        ["«Бесплатный доступ»", "«Образы на тебе в Telegram»"],
        ["Сразу в Telegram"],
    ),
    "AccTgOffer.dc.html": (
        "Бот: тарифы",
        ["Сразу после «подключён»", "Аккаунт ***45, тарифы списком", "Оферта, /stop"],
        ["Кнопка тарифа: T2"],
    ),
    "AccTgPay.dc.html": (
        "Бот: оплата",
        ["T2: «Оплатить 399 ₽» ссылкой на ЮKassa", "T3: «Оплата прошла. Basic до 12 ноября»"],
        ["Приложение: тост S1"],
    ),
    "AccTgRemind.dc.html": (
        "Бот: напоминания",
        ["За 3 дня и в день окончания", "Без цены"],
        ["«Продлить»: T1", "Тот же текст пушем"],
    ),
}
for name, html in OUT.items():
    wr(name, html)

# ── рамка раздела ────────────────────────────────────────────────────────────────────────────

FX, FY, COLS, ROWS = -120, 48500, 6, 4
FW = 120 + (COLS - 1) * 750 + 390 + 24 + 300 + 120
FH = 300 + ROWS * 1204 - 360 + 148
ROW_TITLES = [
    "Android: оплата в приложении",
    "iOS: кнопка сразу в Telegram; стена без кадра",
    "«Сегодня» и лента: где она узнаёт о доступе",
    "Профиль и сообщения бота",
]


def card(title, sees, nxt, left, top):
    lab = f'<span style="display: block; font-size: 12px; line-height: 16px; font-weight: 700; color: {ROSE}">'

    def bullets(items):
        lis = "".join(f'<li style="margin-top: 2px">{t}</li>' for t in items)
        return f'<ul style="margin: 2px 0 0; padding-left: 18px">{lis}</ul>'

    return (
        f'<div style="position: absolute; left: {left}px; top: {top}px; width: 300px; box-sizing: border-box; '
        f'padding: 16px 18px 18px; background: {SURF}; border-radius: 16px; color: {INK}">'
        f'<b style="display: block; font-size: 18px; line-height: 24px">{title}</b>'
        f'<div style="margin-top: 10px; font-size: 15px; line-height: 21px">{lab}Что видит</span>{bullets(sees)}</div>'
        f'<div style="margin-top: 10px; font-size: 15px; line-height: 21px">{lab}Дальше</span>{bullets(nxt)}</div></div>'
    )


parts = [
    '<ul style="position: absolute; left: 120px; top: 36px; margin: 0; padding-left: 22px; font-size: 19px; '
    'line-height: 27px; color: #b9a6ae">'
    "<li>Волна 6: доступ на 30 дней без автопродления, Basic 399 ₽, Pro 699 ₽</li>"
    "<li>Android: оплата на странице ЮKassa во внешнем браузере</li>"
    "<li>iOS: экрана нет, кнопка сразу в Telegram, тарифы присылает бот</li>"
    "<li>Тексты: 24-wave6-spec.md, шаг 3; даты условные</li></ul>"
]
for r, t in enumerate(ROW_TITLES):
    parts.append(
        f'<div style="position: absolute; left: 120px; top: {300 + r * 1204 - 116}px; font-family: Unbounded, '
        "'Golos Text', system-ui, sans-serif; font-weight: 800; letter-spacing: -0.02em; font-size: 26px; "
        f'line-height: 32px; color: #fdf7f9">{t}</div>'
    )
for name, (_, col, row) in GRID.items():
    title, sees, nxt = CARDS[name]
    parts.append(card(title, sees, nxt, 120 + col * 750 + 390 + 24, 300 + row * 1204 + 16))
frame = (
    HEAD.format(title="Доступ на 30 дней: состояния")
    + f'<div style="position: relative; width: {FW}px; height: {FH}px; background: #1f1b1e; color: {INK}; '
    "font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden\">\n"
    + "\n".join(parts)
    + "\n</div>\n"
    + TAIL.format(w=FW, h=FH)
)
wr("FlowAccess.dc.html", frame)

canvas_path = os.path.join(root, "canvas.json")
canvas = json.load(open(canvas_path, encoding="utf-8"))
# I1 «экран бота» снят (владелец 23.10): кнопка на iOS сразу ведёт в Telegram.
RETIRED = ("AccBot.dc.html", "AccBotConsent.dc.html", "AccBotSent.dc.html", "AccBotOff.dc.html")
for name in RETIRED:
    canvas["boards"].pop(name, None)
    if name in canvas["order"]:
        canvas["order"].remove(name)
    if os.path.exists(os.path.join(root, name)):
        os.remove(os.path.join(root, name))
canvas["boards"]["FlowAccess.dc.html"] = {"h": FH, "title": "Доступ на 30 дней: состояния", "w": FW, "x": FX, "y": FY}
if "FlowAccess.dc.html" not in canvas["order"]:
    canvas["order"].append("FlowAccess.dc.html")
for name, (title, col, row) in GRID.items():
    x, y = col * 750, FY + 300 + row * 1204
    taken = [
        k
        for k, b in canvas["boards"].items()
        if k not in (name, "FlowAccess.dc.html")
        and not k.startswith("Flow")
        and x < b["x"] + b["w"]
        and b["x"] < x + 390
        and y < b["y"] + b["h"]
        and b["y"] < y + 844
    ]
    assert not taken, f"{name}: место занято {taken}"
    canvas["boards"][name] = {"h": 844, "is_interactive": True, "title": title, "w": 390, "x": x, "y": y}
    if name not in canvas["order"]:
        canvas["order"].append(name)
json.dump(canvas, open(canvas_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("ok", len(OUT), "boards")
