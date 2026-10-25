# Волна 7: профиль 2.0 «bolder» (владелец 25.10: «визуально очень пресный» → вариант «сильно лучше, берём его»).
# Без новых примитивов: бумага, графит, акцент primaryDeep, Unbounded в заголовках, стекло и затемнение кадра — как
# на стене «Сегодня». Её фото — герой; мерки — плотной сеткой; «Образ на мне» с доступом — единственная заливка
# акцентом; настройки — одним списком.
#
# Порядок: сначала `build_wave7_profile.py` (приватность, шторки, рамка), потом этот — он пересобирает экраны с самим
# профилем и подкладывает новый профиль под шторки мерок, фото и удаления (шторки берёт из готовых артбордов).
import json
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "swapnew"), "project")
base = open(os.path.join(here, "profile_w7_base", "Profile.dc.html"), encoding="utf-8").read()
HEAD = base[: base.index('<div style="flex: none; display: flex; flex-direction: column">')]
TAIL = base[base.rfind("</div>", 0, base.rfind("</x-dc>")) :]  # закрытие корня и хвост страницы

INK, MUTED, ROSE, ACCENT, LINE, SURF = "#272128", "#6b5e64", "#9b3a57", "#a8425f", "#e6d6dc", "#fdf7f9"
HER = "/_blob/abc6db1bb16956ee6dedeeb31dccce26"
DISPLAY = "font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800"
CHEV = (
    '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; '
    'stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg>'
)
CAMERA = (
    '<svg width="{s}" height="{s}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; '
    'stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><path d="M4 8h3l2-2.5h6L17 8h3v11H4z"/>'
    '<circle cx="12" cy="13" r="3.5"/></svg>'
)


def nav():
    return (
        f'<div style="position: relative; flex: none; display: flex; align-items: center; gap: 8px; padding: 12px 0; '
        f'margin-left: -4px; color: {INK}"><a href="Today.dc.html" aria-label="Назад" style="flex: none; width: 24px; '
        'height: 32px; display: flex; align-items: center; color: inherit"><span aria-hidden="true" style="width: 10px; '
        "height: 10px; margin-left: 2px; box-sizing: border-box; border-bottom: 2.5px solid currentColor; border-left: "
        f'2.5px solid currentColor; transform: rotate(45deg)"></span></a><h1 style="margin: 0; {DISPLAY}; '
        'letter-spacing: -0.6px; font-size: 21px; line-height: 26px; white-space: nowrap; color: inherit">Профиль</h1></div>'
    )


def name_line(color, sub_color, sub):
    return (
        f'<span style="flex: 1; display: flex; flex-direction: column; gap: 2px; color: {color}">'
        f'<b style="{DISPLAY}; font-size: 30px; line-height: 34px; letter-spacing: -0.8px">Аня</b>'
        f'<span style="font-size: 13px; line-height: 18px; color: {sub_color}">{sub}</span></span>'
        f'<a href="Profile.dc.html" style="flex: none; min-height: 44px; display: flex; align-items: center; color: {color}; '
        'text-decoration: none; font-size: 14px; font-weight: 600">Изменить имя</a>'
    )


def hero():
    """Она — герой экрана: кадр во всю ширину, имя Unbounded на затемнении, «Заменить» стеклом (как на стене)."""
    return (
        '<section aria-label="Фото для примерки" style="position: relative; flex: none; margin-top: 4px; height: 300px; '
        'border-radius: 20px; overflow: hidden; background: #ece0e5">'
        f'<img src="{HER}" alt="Твоё фото для примерки" style="width: 100%; height: 100%; object-fit: cover; '
        'object-position: 50% 10%">'
        '<div aria-hidden="true" style="position: absolute; inset: 0; background: linear-gradient(180deg, '
        'rgba(20,17,19,0) 48%, rgba(20,17,19,.6) 100%)"></div>'
        '<a href="ProfilePhoto.dc.html" style="position: absolute; top: 12px; right: 12px; height: 36px; padding: 0 14px; '
        "display: flex; align-items: center; gap: 6px; border-radius: 18px; background: rgba(20,17,19,.45); "
        "box-shadow: inset 0 0 0 1px rgba(255,255,255,.18); color: #ffffff; text-decoration: none; font-size: 14px; "
        f'font-weight: 600">{CAMERA.format(s=18, c="#ffffff")}Заменить</a>'
        '<div style="position: absolute; left: 18px; right: 18px; bottom: 16px; display: flex; align-items: flex-end; '
        f'gap: 12px">{name_line("#ffffff", "rgba(255,255,255,.86)", "Фото для примерки")}</div></section>'
    )


def hero_empty():
    """Фото нет: то же место героя — пунктир с одним действием; имя сверху тем же шрифтом."""
    return (
        '<section aria-label="Фото для примерки" style="position: relative; flex: none; margin-top: 4px; height: 300px; '
        f'box-sizing: border-box; border-radius: 20px; border: 1.5px dashed #c9b3bc; background: {SURF}; '
        'display: flex; flex-direction: column; padding: 16px 18px 18px">'
        f'<div style="display: flex; align-items: flex-start; gap: 12px">{name_line(INK, MUTED, "Фото для примерки нет")}</div>'
        '<div style="flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; '
        f'text-align: center">{CAMERA.format(s=28, c=ROSE)}<b style="font-size: 17px; line-height: 22px">Фото в полный рост'
        f'</b><span style="max-width: 260px; font-size: 14px; line-height: 20px; color: {MUTED}">Образы будут на тебе. Пока '
        "«Сегодня» показывает образ вещами.</span></div>"
        '<a href="ProfilePhoto.dc.html" style="flex: none; height: 48px; display: flex; align-items: center; '
        "justify-content: center; gap: 8px; border-radius: 14px; background: #232323; color: #ffffff; text-decoration: none; "
        f'font-size: 15px; font-weight: 600">{CAMERA.format(s=18, c="#ffffff")}Добавить фото</a></section>'
    )


def cell(label, value, href, flex=1, left=False, top=False, hot=False, empty=False):
    lines = (f"border-left: 1px solid {LINE}; " if left else "") + (f"border-top: 1px solid {LINE}; " if top else "")
    bg = "background: #ece0e5; " if hot else ""
    val = f'<span style="color: {ROSE}">{value}</span>' if empty else value
    return (
        f'<a href="{href}" style="flex: {flex}; min-width: 0; display: flex; flex-direction: column; gap: 1px; '
        f'padding: 10px 14px 11px; {lines}{bg}text-decoration: none; color: {INK}">'
        f'<span style="font-size: 12px; line-height: 15px; font-weight: 600; color: {MUTED}">{label}</span>'
        f'<b style="font-size: 17px; line-height: 22px; font-weight: 700; white-space: nowrap; overflow: hidden; '
        f'text-overflow: ellipsis">{val}</b></a>'
    )


def measures(hot=None, empty=()):
    """Мерки плотной сеткой: подпись мелко, значение крупно; тап — та же шторка правки, строка подсвечена."""
    v = {"Фигура": "Талия заметна", "Рост": "165 см", "Верх": "M", "Низ": "44", "Обувь": "38"}
    for k in empty:
        v[k] = "Указать"

    def c(k, href, flex=1, left=False, top=False):
        return cell(k, v[k], href, flex, left, top, hot == k, k in empty)

    return (
        f'<div style="flex: none; margin-top: 10px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; '
        'overflow: hidden"><div style="display: flex">'
        + c("Фигура", "ProfileEdit.dc.html", 1.7)
        + c("Рост", "ProfileEditHeight.dc.html", 1, left=True)
        + '</div><div style="display: flex">'
        + c("Верх", "ProfileEditTop.dc.html", 1, top=True)
        + c("Низ", "ProfileEditBottom.dc.html", 1, left=True, top=True)
        + c("Обувь", "ProfileEditShoes.dc.html", 1, left=True, top=True)
        + "</div></div>"
    )


SWITCH_ON = (
    '<span role="switch" aria-checked="true" aria-label="Образ на мне каждое утро" style="flex: none; position: relative; '
    'width: 50px; height: 30px; border-radius: 15px; background: rgba(255,255,255,.95)"><span style="position: absolute; '
    f'top: 3px; right: 3px; width: 24px; height: 24px; border-radius: 12px; background: {ACCENT}"></span></span>'
)


def morning(sub, access_title, access_sub, href, pill="", switch=True):
    """Единственная заливка акцентом: главная ценность 2.0 и статус доступа (контраст белого на акценте ≈ 5,9:1)."""
    right = (
        f'<span style="flex: none; height: 36px; padding: 0 16px; display: flex; align-items: center; border-radius: 18px; '
        f'background: {SURF}; color: {ROSE}; font-size: 14px; font-weight: 700">{pill}</span>'
        if pill
        else CHEV.format(c="#ffffff")
    )
    return (
        f'<section aria-label="Образ на мне" style="flex: none; margin-top: 12px; border-radius: 18px; background: {ACCENT}; '
        'color: #ffffff; overflow: hidden"><div style="display: flex; align-items: center; gap: 12px; padding: 16px 16px 14px">'
        '<span style="flex: 1; display: flex; flex-direction: column; gap: 3px">'
        f'<b style="{DISPLAY}; font-size: 17px; line-height: 22px; letter-spacing: -0.3px">Образ на мне каждое утро</b>'
        f'<span style="font-size: 13px; line-height: 18px; color: rgba(255,255,255,.84)">{sub}</span></span>'
        f'{SWITCH_ON if switch else ""}</div>'
        f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; padding: 12px 12px 14px 16px; '
        'border-top: 1px solid rgba(255,255,255,.22); text-decoration: none; color: #ffffff">'
        '<span style="flex: 1; display: flex; flex-direction: column; gap: 2px">'
        f'<b style="font-size: 15px; line-height: 20px">{access_title}</b>'
        f'<span style="font-size: 13px; line-height: 18px; color: rgba(255,255,255,.84)">{access_sub}</span></span>{right}</a>'
        "</section>"
    )


def row(title, value="", href="Profile.dc.html", first=False, value_html=""):
    line = "" if first else f"border-top: 1px solid {LINE}; "
    right = value_html or (f'<span style="font-size: 15px; color: {MUTED}">{value}</span>' if value else "")
    return (
        f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 14px; '
        f'{line}text-decoration: none; color: {INK}"><span style="flex: 1; font-size: 16px; line-height: 21px">{title}'
        f"</span>{right}{CHEV.format(c=MUTED)}</a>"
    )


def label(text, top=20):
    return (
        f'<span style="flex: none; margin: {top}px 4px 8px; font-size: 13px; line-height: 18px; font-weight: 600; '
        f'color: {MUTED}">{text}</span>'
    )


def group(rows):
    return (
        f'<div style="flex: none; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; overflow: hidden">'
        f"{rows}</div>"
    )


REPLY = (
    f'<span style="display: flex; align-items: center; gap: 6px; font-size: 15px; color: {ROSE}"><span aria-hidden="true" '
    'style="width: 8px; height: 8px; border-radius: 4px; background: #d2718e"></span>Есть ответ</span>'
)


def settings():
    friend = (
        f'<a href="Profile.dc.html" style="flex: none; margin-top: 12px; display: flex; align-items: center; gap: 12px; '
        f'min-height: 60px; padding: 10px 12px 10px 16px; border-radius: 16px; background: {SURF}; border: 1px solid {LINE}; '
        f'text-decoration: none; color: {INK}"><span style="flex: 1; display: flex; flex-direction: column; gap: 2px">'
        f'<b style="font-size: 16px; line-height: 21px; color: {ROSE}">Позвать подругу</b><span style="font-size: 13px; '
        f'line-height: 18px; color: {MUTED}">Ссылка, по которой она попадёт к тебе в SWAP</span></span>'
        f"{CHEV.format(c=ROSE)}</a>"
    )
    return (
        label("Настройки")
        + group(
            row("Город", "Казань", first=True)
            + row("Пуши", "Включены")
            + row("Telegram", "Подключён")
            + row("Данные и приватность", href="ProfilePrivacy.dc.html")
            + row("Документы", href="ProfileDocs.dc.html")
        )
        + label("Помощь")
        + group(row("Написать нам", first=True, value_html=REPLY))
        + friend
        + f'<div style="flex: none; margin-top: 12px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; '
        f'overflow: hidden"><a href="Login.dc.html" style="display: flex; align-items: center; gap: 10px; min-height: 52px; '
        f'padding: 0 14px; text-decoration: none; color: {INK}"><span style="flex: 1; font-size: 16px; line-height: 21px; '
        f'font-weight: 500">Выйти</span><span style="font-size: 14px; color: {MUTED}">+7 ··· ··· ·· 42</span></a></div>'
        '<div style="flex: none; display: flex; flex-direction: column; align-items: center; margin-top: 18px">'
        f'<a href="ProfileDelete.dc.html" style="display: flex; align-items: center; min-height: 44px; padding: 0 12px; '
        f'text-decoration: none; color: {MUTED}; font-size: 14px">Удалить аккаунт</a><span style="font-size: 12px; '
        f'line-height: 16px; color: {MUTED}">Версия 2.0.0</span></div>'
    )


ON_ME = "Выключишь, и «Сегодня» покажет образ вещами. Фото останется."
BASIC = dict(sub=ON_ME, access_title="Basic до 12 ноября", access_sub="ещё 3 примерки", href="AccPayUpgrade.dc.html",
             pill="Продлить")
FREE_IOS = dict(sub=ON_ME, access_title="Бесплатный доступ", access_sub="Образы на тебе в Telegram",
                href="AccIosSent.dc.html")
ENDED = dict(sub="Сейчас образ вещами: доступ закончился.", access_title="Бесплатный доступ",
             access_sub="Каждое утро на тебе: Basic", href="AccPay.dc.html")
NOPHOTO = dict(sub="Появится, когда будет фото.", access_title="Бесплатный доступ",
               access_sub="Каждое утро на тебе: Basic", href="AccPay.dc.html", switch=False)


def page(title, m, shift=0, hot=None, photo=True, empty=(), overlay=""):
    body = nav() + (hero() if photo else hero_empty()) + measures(hot, empty) + morning(**m) + settings()
    wrap = (
        f'<div style="flex: none; display: flex; flex-direction: column{"; margin-top: " + str(shift) + "px" if shift else ""}">'
        f"\n{body}\n</div>"
    )
    return re.sub(r"<title>.*?</title>", f"<title>{title}</title>", HEAD, count=1) + wrap + overlay + TAIL


def overlay_of(name):
    """Затемнение и шторка из готового артборда (их собрал `build_wave7_profile.py` или исходный сборщик)."""
    s = open(os.path.join(root, name), encoding="utf-8").read()
    i = s.rindex('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,', 0,
                 s.index('<section role="dialog"'))
    j = s.rfind("</div>", 0, s.rfind("</x-dc>"))
    return s[i:j]


def title_of(name):
    s = open(os.path.join(root, name), encoding="utf-8").read()
    return re.search(r"<title>(.*?)</title>", s).group(1)


BOTTOM_SHIFT = -560
OUT = {
    "Profile.dc.html": page("Профиль", BASIC),
    "ProfileBottom.dc.html": page("Профиль: внизу", BASIC, BOTTOM_SHIFT),
    "ProfileIos.dc.html": page("Профиль: бесплатный, iOS", FREE_IOS),
    "ProfileEnded.dc.html": page("Профиль: доступ закончился", ENDED),
    "ProfileNoPhoto.dc.html": page("Профиль: фото нет", NOPHOTO, photo=False, empty=("Рост", "Низ")),
}
SHEETS = {  # артборд: (подсвеченная мерка, сдвиг фона)
    "ProfileEdit.dc.html": ("Фигура", 0),
    "ProfileEditHeight.dc.html": ("Рост", 0),
    "ProfileEditTop.dc.html": ("Верх", 0),
    "ProfileEditBottom.dc.html": ("Низ", 0),
    "ProfileEditShoes.dc.html": ("Обувь", 0),
    "ProfilePhoto.dc.html": (None, 0),
    "ProfilePhotoDelete.dc.html": (None, 0),
    "ProfileDelete.dc.html": (None, BOTTOM_SHIFT),
    "ProfileDeleteIos.dc.html": (None, BOTTOM_SHIFT),
}
for name, (hot, shift) in SHEETS.items():
    OUT[name] = page(title_of(name), BASIC, shift, hot=hot, overlay=overlay_of(name))
for name, html in OUT.items():
    open(os.path.join(root, name), "w", encoding="utf-8").write(html)

# Временные артборды варианта сняты: вариант стал профилем.
cpath = os.path.join(root, "canvas.json")
c = json.load(open(cpath, encoding="utf-8"))
for name in ("ProfileBold.dc.html", "ProfileBoldBottom.dc.html"):
    c["boards"].pop(name, None)
    if name in c["order"]:
        c["order"].remove(name)
    if os.path.exists(os.path.join(root, name)):
        os.remove(os.path.join(root, name))
json.dump(c, open(cpath, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("ok", len(OUT), "boards")
