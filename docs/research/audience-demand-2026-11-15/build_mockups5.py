"""Макеты шага 13 фазы 3 (SPEC-3): новый вход через мудборд, после гейтов пути и юриста 17.11.

Запуск: python3 build_mockups5.py. Пишет Onb3*.dc.html в исходники холста и ставит их рядом «Фаза 3»
под рядом «Фаза 2». Существующие артборды не меняет: анкета собирается из копий M1–M3 с новой
шапкой, остальное рисуется заново в той же системе (бумага #F3EEE7, Unbounded, Golos, кнопки
#232323, акцент #9b3a57). Тексты черновые: отдельный проход A10 и юрист по «Твоё фото».
"""

import json
import pathlib
import shutil

SRC = pathlib.Path(__file__).resolve().parents[1] / "new-accent-2026-10-13/canvas-src/swapnew/project"
TOOLS = SRC.parents[1] / "tools"

INK, MUTED, ACCENT, LINE, CARD, PAPER = "#272128", "#6b5e64", "#9b3a57", "#e6d6dc", "#fdf7f9", "#F3EEE7"
FRAME_ON_HER = "/_blob/3dabc10d9ef8d613548a5db428c94e77"
PACK = {
    "coat": "/_blob/2a043e6b49fab4b10f417e41ad4ea673",
    "bag": "/_blob/b8eca116733794bf6f1fa60e38149503",
    "top": "/_blob/aec13ef396dd34d8dacf9bbb2f28c982",
    "skirt": "/_blob/70617f69710708fa7db9cfaf55894d94",
    "shoes": "/_blob/1e104e1494ce2853a20adb6dba7f4ca0",
}
BTN = (
    "height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; "
    "border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600"
)
H1 = (
    "margin: 12px 0 0; font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; "
    "letter-spacing: -0.02em; font-size: 26px; line-height: 30px; text-wrap: balance"
)
SUB = f"margin: 8px 0 0; font-size: 15px; line-height: 21px; color: {MUTED}; text-wrap: pretty"
BACK_SVG = (
    f'<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: {INK}; '
    'stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"></path></svg>'
)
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
a{{color:#9b3a57}}
.ob-pulse{{animation:ob-pulse 1.4s ease-in-out infinite}}
@keyframes ob-pulse{{0%,100%{{opacity:.35}}50%{{opacity:1}}}}
@media (prefers-reduced-motion: reduce){{.ob-pulse{{animation:none}}}}
</style>
</helmet>
"""
TAIL = """
</x-dc>
<script type="text/x-dc-logic">
class Component extends DCLogic {
  renderVals() {
    return {};
  }
}
</script>
</body>
</html>
"""


def page(title: str, body: str, *, bg: str = PAPER, pad: str = "54px 24px 34px") -> str:
    return (
        HEAD.format(title=title)
        + f'<div style="position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: {pad}; '
        f"display: flex; flex-direction: column; background: {bg}; color: {INK}; "
        f"font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden\">"
        + body
        + "</div>"
        + TAIL
    )


def topbar(step: str = "", right: str = "", back: bool = True) -> str:
    b = (
        f'<a href="#" aria-label="Назад" style="flex: none; width: 44px; height: 44px; margin-left: -12px; '
        f'display: flex; align-items: center; justify-content: center">{BACK_SVG}</a>'
        if back
        else '<span style="width: 32px"></span>'
    )
    s = f'<span style="flex: 1; font-size: 13px; line-height: 18px; font-weight: 600; color: {MUTED}">{step}</span>'
    r = (
        f'<a href="#" style="display: flex; align-items: center; min-height: 44px; font-size: 15px; '
        f'font-weight: 600; text-decoration: none; color: {MUTED}">{right}</a>'
        if right
        else ""
    )
    return f'<div style="display: flex; align-items: center; gap: 4px; margin-top: 4px; min-height: 44px">{b}{s}{r}</div>'


def primary(label: str, top: str = "auto") -> str:
    return f'<a href="#" style="{BTN}; margin-top: {top}; background: #232323; color: #ffffff">{label}</a>'


def secondary(label: str) -> str:
    return (
        f'<a href="#" style="{BTN}; margin-top: 8px; background: transparent; color: {INK}; '
        f'box-shadow: inset 0 0 0 1.5px {LINE}">{label}</a>'
    )


def textlink(label: str) -> str:
    return (
        f'<a href="#" style="align-self: center; min-height: 44px; display: flex; align-items: center; '
        f'margin-top: 4px; font-size: 15px; font-weight: 600; color: {MUTED}; text-decoration: none">{label}</a>'
    )


# ── 1–3. Вопросы: копии M1–M3 с новой шапкой ─────────────────────────────────────────────────


def question(base: str, title: str, old_step: str, new_step: str, old_right: str, sub_from: str = "", sub_to: str = "") -> str:
    s = (SRC / base).read_text()
    i, j = s.index("<title>"), s.index("</title>")
    s = s[: i + 7] + title + s[j:]
    old = s[s.index('<div style="display: flex; align-items: center; justify-content: space-between; margin-top: 4px; min-height: 44px">') :]
    old = old[: old.index("</div>") + 6]
    s = s.replace(old, topbar(new_step, "Пропустить"), 1)
    if sub_from:
        assert sub_from in s, sub_from
        s = s.replace(sub_from, sub_to, 1)
    return s


def colors_reel() -> str:
    """В3 рулеткой, как `ColorReel` в приложении (владелец 21.10 и 17.11: веер неудобный)."""
    picked = [("Молочный", "#F1EADF"), ("Бордо", "#64232E")]
    slots = "".join(
        '<span style="width: 72px; display: flex; flex-direction: column; align-items: center; gap: 6px">'
        f'<span style="position: relative; width: 56px; height: 56px; border-radius: 28px; background: {hx}; '
        'box-shadow: inset 0 0 0 1px rgba(39,33,40,.12)"><span style="position: absolute; right: -2px; top: -2px; '
        'width: 20px; height: 20px; border-radius: 10px; background: #272128; color: #fff; font-size: 12px; '
        'display: flex; align-items: center; justify-content: center">✕</span></span>'
        f'<span style="font-size: 12px; font-weight: 600">{name}</span></span>'
        for name, hx in picked
    ) + (
        '<span style="width: 72px; display: flex; flex-direction: column; align-items: center; gap: 6px">'
        '<span style="width: 56px; height: 56px; box-sizing: border-box; border-radius: 28px; border: 1.5px dashed rgba(39,33,40,.28); '
        f'display: flex; align-items: center; justify-content: center; font-size: 14px; color: {MUTED}">3</span>'
        f'<span style="font-size: 12px; color: {MUTED}">свободно</span></span>'
    )
    reel_colors = ["#CDB79E", "#E8C9C9", "#393C40", "#686C70", "#6B6B47"]
    tiles = ""
    for i, hx in enumerate(reel_colors):
        centre = i == 2
        tiles += (
            f'<span style="flex: none; width: 76px; height: 104px; box-sizing: border-box; border-radius: 20px; background: {hx}; '
            f'border: 2.5px solid {ACCENT if centre else "rgba(39,33,40,.12)"}; '
            f'transform: scale({1.12 if centre else 0.9}); opacity: {1 if centre else 0.82}"></span>'
        )
    body = (
        topbar("3 из 3", "Пропустить")
        + f'<h1 style="{H1}">Какие цвета твои?</h1>'
        + f'<p style="{SUB}">Возьми до трёх: по ним подберу вещи.</p>'
        + f'<div style="display: flex; justify-content: center; gap: 22px; margin-top: 22px">{slots}</div>'
        + '<p style="margin: 26px 0 0; text-align: center; font-family: Unbounded, \'Golos Text\', sans-serif; font-weight: 800; '
        'font-size: 22px; line-height: 26px; letter-spacing: -0.3px">Угольный</p>'
        + f'<div style="display: flex; justify-content: center; gap: 12px; margin: 18px -24px 0; padding: 8px 0">{tiles}</div>'
        + f'<a href="#" style="align-self: center; margin-top: 10px; min-height: 44px; padding: 0 22px; border-radius: 999px; '
        f'background: {ACCENT}; color: #fff; display: flex; align-items: center; gap: 6px; text-decoration: none; '
        'font-size: 15px; font-weight: 600">+&nbsp;Взять</a>'
        + primary("Дальше", "auto")
    )
    return page("Вход: вопрос 3 из 3, цвета рулеткой", body)


# ── 4–6. «Твоё фото» ─────────────────────────────────────────────────────────────────────────


def mark(title: str, consequence: str, detail: str, *, checked: bool = False, disabled: str = "") -> str:
    box = (
        f'<span aria-hidden="true" style="flex: none; width: 24px; height: 24px; margin-top: 1px; box-sizing: border-box; '
        f'border-radius: 7px; border: 2px solid {"#c9b8bf" if disabled else INK}; '
        f'background: {INK if checked else "transparent"}"></span>'
    )
    note = (
        f'<span style="display: block; margin-top: 4px; font-size: 13px; line-height: 18px; font-weight: 600; color: {MUTED}">{disabled}</span>'
        if disabled
        else ""
    )
    color = "#a2959b" if disabled else INK
    return (
        f'<label style="display: flex; gap: 12px; padding: 11px 0; border-top: 1px solid {LINE}; color: {color}">'
        f"{box}<span style=\"flex: 1; min-width: 0\">"
        f'<b style="display: block; font-size: 16px; line-height: 21px; font-weight: 600">{title}</b>'
        f'<span style="display: block; margin-top: 2px; font-size: 14px; line-height: 19px">{consequence}</span>'
        f'<span style="display: block; margin-top: 4px; font-size: 13px; line-height: 18px; color: {"#a2959b" if disabled else MUTED}">{detail} '
        f'<a href="#" style="color: {MUTED}; text-decoration: underline">Политика</a></span>{note}'
        "</span></label>"
    )


MARK1 = (
    "Примерять образы на моём фото",
    "Увидишь образы на себе. Первый от Нити примерю сразу.",
    "Фото уходит в fashn.ai (США) только для примерки, просим не учить на нём модели. Удалить можно в Профиле.",
)
MARK2 = (
    "Моё лицо на коллаже",
    "Нарисую мудборд с тобой. Без отметки коллаж будет без лица.",
    "Фото уходит в Higgsfield (США), готовый коллаж смотрит Anthropic (США), чтобы подобрать образы. "
    "Higgsfield может учить на изображениях свои модели и не удаляет их по запросу.",
)


def choice(label: str, sub: str, img: str, selected: bool, *, figure: bool = False) -> str:
    ring = f"box-shadow: 0 0 0 2px {INK}" if selected else f"box-shadow: inset 0 0 0 1px {LINE}"
    inner = (
        f'<img src="{img}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 15%">'
        if not figure
        else (
            '<svg width="46" height="96" viewBox="0 0 64 132" aria-hidden="true" style="display: block; margin: 11px auto 0">'
            '<circle cx="32" cy="14" r="11" fill="#cdbcc3"/><path d="M14 40 Q32 28 50 40 L54 86 Q46 90 44 132 L36 132 L32 96 '
            'L28 132 L20 132 Q18 90 10 86 Z" fill="#cdbcc3"/></svg>'
        )
    )
    return (
        f'<a href="#" style="flex: 1; display: flex; flex-direction: column; gap: 6px; text-decoration: none; color: {INK}">'
        f'<span style="display: block; height: 118px; border-radius: 16px; overflow: hidden; background: {CARD}; {ring}">{inner}</span>'
        f'<b style="font-size: 15px; line-height: 20px">{label}</b>'
        f'<span style="margin-top: -4px; font-size: 13px; line-height: 18px; color: {MUTED}">{sub}</span></a>'
    )


def photo_screen(title: str, *, figure: bool) -> str:
    tiles = (
        '<div style="display: flex; gap: 12px; margin-top: 14px">'
        + choice("Моё фото", "в полный рост" if figure else "Заменить", FRAME_ON_HER, not figure)
        + choice("Готовая фигура", "силуэт по размеру", "", figure, figure=True)
        + "</div>"
    )
    only = f'<p style="margin: 10px 0 0; font-size: 13px; line-height: 18px; color: {MUTED}">На фото только ты, в полный рост.</p>'
    marks = mark(*MARK1, checked=False) + mark(
        *MARK2, disabled="Нужно твоё фото: у фигуры лица нет." if figure else ""
    )
    body = (
        topbar("", "Потом")
        + f'<h1 style="{H1}">Твоё фото</h1>'
        + tiles
        + only
        + f'<div style="margin-top: 8px">{marks}</div>'
        + primary("Дальше", "auto")
    )
    return page(title, body)


def photo_retry() -> str:
    body = (
        topbar("", "")
        + f'<h1 style="{H1}">Это фото не подойдёт</h1>'
        + f'<p style="{SUB}">На нём видно не тебя одну в полный рост. Выбери другое или иди дальше на готовой фигуре.</p>'
        + f'<span style="align-self: center; margin-top: 28px; width: 200px; height: 280px; border-radius: 20px; '
        f'overflow: hidden; box-shadow: inset 0 0 0 1px {LINE}; opacity: .45"><img src="{FRAME_ON_HER}" alt="" '
        'style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 15%; filter: grayscale(1)"></span>'
        + primary("Выбрать другое фото", "auto")
        + secondary("Дальше на готовой фигуре")
    )
    return page("Фото не подошло: два выхода", body)


# ── 7–9, 16. Ожидание коллажа: одна просьба за раз ───────────────────────────────────────────


def wait_base(title: str, ask: str, *, head: str = "Рисую твой мудборд", sub: str = "Около минуты. Можно уйти, пришлю, когда будет готов.") -> str:
    s = (SRC / "MoodBuild.dc.html").read_text()
    i, j = s.index("<title>"), s.index("</title>")
    s = s[: i + 7] + title + s[j:]
    s = s.replace(">Рисую твой мудборд<", f">{head}<", 1)
    s = s.replace(">Минута. Можно уйти, пришлю, когда будет готов.<", f">{sub}<", 1)
    s = s.replace('>Потом</a></div><h1', '></a></div><h1', 1)
    # Коллаж-заглушка ниже: укорачиваем, чтобы под ней встала одна просьба.
    s = s.replace("width: 288px; height: 432px", "width: 220px; height: 300px", 1)
    end = s.rindex("</div>\n</x-dc>")
    return s[:end] + ask + s[end:]


def ask_card(head: str, sub: str, main: str, alt: str = "Потом", extra: str = "") -> str:
    return (
        f'<section style="position: absolute; left: 16px; right: 16px; bottom: 30px; z-index: 5; padding: 18px 18px 10px; '
        f'background: {CARD}; border-radius: 22px; box-shadow: 0 10px 30px -12px rgba(44,42,38,.35); display: flex; flex-direction: column">'
        f'<b style="font-size: 18px; line-height: 23px">{head}</b>'
        f'<p style="margin: 4px 0 0; font-size: 14px; line-height: 19px; color: {MUTED}">{sub}</p>{extra}'
        f'<a href="#" style="{BTN}; margin-top: 14px; background: #232323; color: #ffffff">{main}</a>'
        f'{textlink(alt)}</section>'
    )


CITY = ask_card(
    "Где ты сейчас?",
    "Город нужен для погоды: «Сегодня» подберёт образ под неё.",
    "Определить город",
    "Выбрать из списка",
)
PUSH = ask_card(
    "Прислать, когда будет готов?",
    "Коллаж и первый образ придут уведомлением, можно закрыть приложение.",
    "Да, пришли",
)
LONG = ask_card(
    "Дольше обычного",
    "Коллаж ещё рисуется. Можно идти дальше: Нить подберёт образы по твоим ответам, а коллаж пришлю.",
    "Продолжить без коллажа",
    "Подожду",
)
OFFLINE = ask_card(
    "Нет связи",
    "Коллаж рисуется дальше. Покажу, как появится сеть, ответы сохранены.",
    "Повторить",
    "Закрыть, пришлёшь потом",
)


# ── 10. Коллаж ───────────────────────────────────────────────────────────────────────────────


def collage() -> str:
    body = (
        topbar("", "", back=False)
        + f'<h1 style="{H1}; margin-top: 0">Твой мудборд</h1>'
        + f'<p style="{SUB}">Тихий шёлк · Собранная · Тёплый графит</p>'
        + '<span style="align-self: center; margin-top: 16px; width: 300px; height: 450px; border-radius: 22px; overflow: hidden; '
        'box-shadow: 0 16px 40px -18px rgba(44,42,38,.55)"><img src="mood/collage.jpg" alt="Коллаж" '
        'style="width: 100%; height: 100%; object-fit: cover"></span>'
        + f'<p style="margin: 12px 0 0; text-align: center; font-size: 14px; line-height: 19px; color: {MUTED}">'
        '<span class="ob-pulse">●</span>&nbsp;Нить уже подбирает образы под него</p>'
        + primary("Смотреть образы", "auto")
        + textlink("Не то, нарисовать ещё раз")
    )
    return page("Коллаж: одна кнопка вперёд", body)


# ── 11–14. Нить и первый образ на одном экране ───────────────────────────────────────────────


def layout(items: list[tuple[str, int, int, int, float]]) -> str:
    return "".join(
        f'<img src="{PACK[k]}" alt="" style="position: absolute; left: {x}px; top: {y}px; width: {w}px; '
        f'object-fit: contain; transform: rotate({r}deg); filter: drop-shadow(0 4px 6px rgba(44,42,38,.16))">'
        for k, x, y, w, r in items
    )


LOOK_A = [("coat", 22, 8, 104, -4), ("skirt", 36, 92, 86, 2.5), ("shoes", 92, 156, 52, -10)]
LOOK_B = [("top", 26, 10, 100, -3), ("skirt", 34, 96, 86, 2), ("bag", 90, 150, 56, 6)]
LOOK_C = [("coat", 30, 10, 96, 3), ("top", 20, 70, 80, -5), ("bag", 92, 146, 54, -6)]


def card(inner: str, label: str, *, frame: str = "", pending: bool = False, note: str = "") -> str:
    shade = (
        '<span class="ob-pulse" style="position: absolute; inset: 0; background: linear-gradient(180deg, rgba(253,247,249,0) 40%, rgba(155,58,87,.16))"></span>'
        if pending
        else ""
    )
    pill = (
        f'<span style="position: absolute; left: 8px; bottom: 8px; z-index: 6; height: 32px; padding: 0 12px; border-radius: 16px; '
        f'background: rgba(253,247,249,.94); font-size: 13px; font-weight: 600; display: flex; align-items: center">{note}</span>'
        if note
        else ""
    )
    img = (
        f'<img src="{frame}" alt="Образ на тебе" style="position: absolute; inset: 0; width: 100%; height: 100%; '
        'object-fit: cover; object-position: 50% 18%">'
        if frame
        else inner
    )
    return (
        f'<span aria-label="{label}" style="position: relative; flex: none; display: block; width: 156px; height: 208px; '
        f'box-sizing: border-box; border: 1px solid {LINE}; border-radius: 20px; overflow: hidden; background: {CARD}">'
        f"{img}{shade}{pill}</span>"
    )


NIT_HEAD = (
    '<div style="display: flex; align-items: center; gap: 10px">'
    '<svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true" style="flex: none"><circle cx="20" cy="20" r="20" fill="#9b3a57"></circle>'
    '<path d="M10.5 30.5 L26.5 12.5" stroke="#fdf7f9" stroke-width="2.1" stroke-linecap="round"></path>'
    '<path d="M25.6 13.6 C 31 9.5, 35.5 15.5, 31 19 C 26.5 22.5, 22 28, 26.5 30.5" fill="none" stroke="#f3dde4" stroke-width="2" stroke-linecap="round"></path></svg>'
    '<span style="display: flex; flex-direction: column"><b style="font-size: 16px; line-height: 20px">Нить</b>'
    f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">по твоему мудборду</span></span></div>'
)
NIT_TEXT = (
    f'<p style="margin: 14px 0 0; padding: 10px 14px; background: {CARD}; border: 1px solid {LINE}; border-radius: 20px 20px 20px 6px; '
    'font-size: 15px; line-height: 21px">На коллаже мягкий графит и шёлк. Собрала три образа из магазинов: '
    "пальто с юбкой, топ к той же юбке и пальто на выход.</p>"
)


def nit(title: str, first: str, tail: str, *, text: bool = True) -> str:
    cards = (
        '<div style="display: flex; gap: 10px; margin: 14px -24px 0 0; overflow: hidden">'
        + first
        + card(layout(LOOK_B), "Образ раскладкой")
        + card(layout(LOOK_C), "Образ раскладкой")
        + "</div>"
    )
    skeleton = (
        '<div style="margin-top: 14px; display: flex; flex-direction: column; gap: 8px">'
        f'<span class="ob-pulse" style="height: 14px; width: 86%; border-radius: 7px; background: {LINE}"></span>'
        f'<span class="ob-pulse" style="height: 14px; width: 64%; border-radius: 7px; background: {LINE}"></span></div>'
    )
    body = (
        topbar("", "", back=False)
        + NIT_HEAD
        + (NIT_TEXT if text else skeleton)
        + cards
        + tail
    )
    return page(title, body, bg="#f4ebef")


def react() -> str:
    return (
        f'<p style="margin: 18px 0 0; font-size: 17px; line-height: 22px; font-weight: 600">Как тебе первый образ?</p>'
        '<div style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); gap: 10px; margin-top: 10px">'
        f'<a href="#" style="{BTN}; background: transparent; color: {INK}; box-shadow: inset 0 0 0 1.5px {LINE}">Не очень</a>'
        f'<a href="#" style="{BTN}; background: #a8425f; color: #ffffff; font-weight: 700">♥&nbsp;Нравится</a></div>'
        f'<span style="margin-top: auto"></span>'
    )


def nit_wait_note(text: str) -> str:
    return (
        f'<p style="margin: 16px 0 0; font-size: 14px; line-height: 19px; color: {MUTED}">{text}</p>'
        + primary("Дальше", "auto")
    )


# ── 15. «Сегодня» с первым ответом Нити у поля ───────────────────────────────────────────────


def today() -> str:
    s = (SRC / "FreeTodayFlat.dc.html").read_text()
    i, j = s.index("<title>"), s.index("</title>")
    s = s[: i + 7] + "Сегодня: финал входа, ответ Нити у поля" + s[j:]
    a = s.index('<a href="TodayScroll.dc.html"')
    b = s.index("</a>", a) + 4
    thumbs = "".join(
        f'<span style="flex: none; position: relative; width: 44px; height: 56px; border-radius: 8px; overflow: hidden; '
        f'background: {CARD}; box-shadow: inset 0 0 0 1px {LINE}">{inner}</span>'
        for inner in (
            f'<img src="{FRAME_ON_HER}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 15%">',
            f'<img src="{PACK["top"]}" alt="" style="position: absolute; left: 6px; top: 6px; width: 32px">',
            f'<img src="{PACK["coat"]}" alt="" style="position: absolute; left: 6px; top: 6px; width: 32px">',
        )
    )
    block = (
        f'<section aria-label="Нить по твоему мудборду" style="position: absolute; left: 0; right: 0; top: 590px; bottom: 84px; '
        f'box-sizing: border-box; padding: 12px 16px 0; background: #f4ebef; border-radius: 24px 24px 0 0; color: {INK}">'
        f'<a href="#" style="display: flex; align-items: center; gap: 8px; text-decoration: none; color: {INK}">{thumbs}'
        '<span style="flex: 1; min-width: 0; margin-left: 4px; display: flex; flex-direction: column">'
        '<b style="font-size: 14px; line-height: 19px">Нить: 3 образа по мудборду ›</b>'
        f'<span style="font-size: 12px; line-height: 16px; color: {MUTED}">первый уже на тебе</span></span></a>'
        f'<a href="#" style="margin-top: 12px; height: 48px; display: flex; align-items: center; padding: 0 16px; border-radius: 24px; '
        f'background: {CARD}; box-shadow: inset 0 0 0 1px {LINE}; color: {MUTED}; text-decoration: none; font-size: 15px">'
        "Спроси, с чем носить…</a></section>"
    )
    return s[:a] + block + s[b:]


OUT: dict[str, tuple[str, str]] = {
    "Onb3Deck.dc.html": (
        "В1 · Вопрос 1 из 3: доски, назад и «Пропустить»",
        question(
            "MoodDeck.dc.html",
            "Вход: вопрос 1 из 3",
            "3 из 10",
            "1 из 3",
            "Потом",
            "Вправо нравится, влево не моё. Тап увеличит доску.",
            "По ним соберу образы под тебя. Вправо нравится, влево не моё.",
        ),
    ),
    "Onb3Words.dc.html": (
        "В2 · Вопрос 2 из 3: какая ты",
        question("MoodWords.dc.html", "Вход: вопрос 2 из 3", "2 из 3", "2 из 3", "Потом"),
    ),
    "Onb3Colors.dc.html": ("В3 · Вопрос 3 из 3: цвета рулеткой, как в приложении", colors_reel()),
    "Onb3Photo.dc.html": ("В4 · Твоё фото: фото, две пустые отметки", photo_screen("Вход: твоё фото", figure=False)),
    "Onb3PhotoFigure.dc.html": (
        "В4′ · Готовая фигура: отметка лица неактивна",
        photo_screen("Вход: готовая фигура", figure=True),
    ),
    "Onb3PhotoRetry.dc.html": ("В4″ · Фото не подошло: другое или фигура", photo_retry()),
    "Onb3WaitCity.dc.html": ("В5 · Ожидание коллажа: город", wait_base("Вход: рисую мудборд, город", CITY)),
    "Onb3WaitPush.dc.html": ("В5′ · Ожидание коллажа: пуш", wait_base("Вход: рисую мудборд, пуш", PUSH)),
    "Onb3WaitLong.dc.html": (
        "В5″ · 60 секунд: дальше без коллажа",
        wait_base("Вход: коллаж дольше обычного", LONG, sub="Дольше обычного."),
    ),
    "Onb3Offline.dc.html": (
        "В5‴ · Обрыв связи на ожидании",
        wait_base("Вход: нет связи", OFFLINE),
    ),
    "Onb3Collage.dc.html": ("В6 · Коллаж: вперёд, «Не то» ссылкой", collage()),
    "Onb3NitFill.dc.html": (
        "В7 · Нить собирает: скелет, образы вещами",
        nit(
            "Вход: Нить собирает",
            card(layout(LOOK_A), "Образ примеряется", pending=True, note="Примеряю на тебе…"),
            nit_wait_note("Первый образ примеряю на тебе, это меньше минуты."),
            text=False,
        ),
    ),
    "Onb3NitTrying.dc.html": (
        "В7′ · Текст и образы готовы, кадр дорисовывается",
        nit(
            "Вход: кадр на тебе рисуется",
            card(layout(LOOK_A), "Образ примеряется", pending=True, note="Примеряю на тебе…"),
            nit_wait_note("Первый образ примеряю на тебе, это меньше минуты."),
        ),
    ),
    "Onb3NitReady.dc.html": (
        "В7″ · Кадр на ней: «Нравится / Не очень»",
        nit("Вход: первый образ на тебе", card("", "Образ на тебе", frame=FRAME_ON_HER, note="На тебе"), react()),
    ),
    "Onb3NitLate.dc.html": (
        "В7‴ · 90 секунд без кадра: образы вещами, кадр пушем",
        nit(
            "Вход: кадр придёт позже",
            card(layout(LOOK_A), "Образ раскладкой", note="Кадр пришлю"),
            nit_wait_note("Кадр на тебе ещё рисуется. Пришлю, как будет готов, а пока смотри образы."),
        ),
    ),
    "Onb3NoPhoto.dc.html": (
        "В7⁗ · Без фото: образы вещами, без примерки",
        nit("Вход: без фото", card(layout(LOOK_A), "Образ раскладкой"), primary("Дальше", "auto")),
    ),
    "Onb3Today.dc.html": ("В8 · «Сегодня»: финал входа, Нить у поля", today()),
}


def main() -> None:
    canvas_path = SRC / "canvas.json"
    backup = TOOLS / "canvas.before-p3.json"
    if not backup.exists():
        shutil.copy(canvas_path, backup)
    for name, (_t, html) in OUT.items():
        (SRC / name).write_text(html)
    canvas = json.loads(canvas_path.read_text())
    y = canvas["boards"]["FreeTodayFlat.dc.html"]["y"] + 844 + 250
    canvas["notes"]["p3_title"] = {"x": 0, "y": y - 190, "text": "Фаза 3: вход через мудборд (после гейтов 17.11)", "kind": "title1"}
    for n, name in enumerate(OUT):
        canvas["boards"][name] = {"x": n * 470, "y": y, "w": 390, "h": 844, "title": OUT[name][0]}
        if name not in canvas["order"]:
            canvas["order"].append(name)
    canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
    print("ok", len(OUT))


if __name__ == "__main__":
    main()
