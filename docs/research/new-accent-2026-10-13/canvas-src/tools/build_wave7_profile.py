# Волна 7: профиль 2.0 по гейтам (бриф impeccable подтверждён 23.10, `27-wave7-spec.md` 3.1).
# Сборщик профиля (`build_profile.py`) не запускается: его помощник `build_wait1.py` потерян при переносе из
# /private/tmp. Поэтому правим готовые артборды точечно. Оригиналы до правки — `tools/profile_w7_base/`: скрипт всегда
# собирает из них, повторный запуск ничего не задваивает. Раскладка до правки — `tools/canvas.before-w7.json`.
import json
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "swapnew"), "project")
BASE = os.path.join(here, "profile_w7_base")

INK, MUTED, ROSE, LINE, SURF = "#272128", "#6b5e64", "#9b3a57", "#e6d6dc", "#fdf7f9"
CHEV = (
    f'<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {MUTED}; '
    'stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg>'
)


def rd(name):
    return open(os.path.join(BASE, name), encoding="utf-8").read()


def wr(name, s):
    open(os.path.join(root, name), "w", encoding="utf-8").write(s)


def rep(s, a, b, count=1):
    assert s.count(a) == count, (a[:80], s.count(a))
    return s.replace(a, b)


def retitle(s, title):
    return re.sub(r"<title>.*?</title>", f"<title>{title}</title>", s, count=1)


def switch(on=True):
    bg, side = ("#a8425f", "right") if on else ("#b3a1a9", "left")
    return (
        f'<span role="switch" aria-checked="{"true" if on else "false"}" style="flex: none; position: relative; width: 50px; '
        f'height: 30px; border-radius: 15px; background: {bg}"><span style="position: absolute; top: 3px; {side}: 3px; '
        'width: 24px; height: 24px; border-radius: 12px; background: #ffffff; box-shadow: 0 1px 3px rgba(0,0,0,.2)"></span></span>'
    )


def two_lines(title, sub):
    return (
        '<span style="flex: 1; display: flex; flex-direction: column; gap: 2px">'
        f'<b style="font-size: 15px; line-height: 20px">{title}</b>'
        f'<span style="font-size: 13px; line-height: 18px; color: {MUTED}">{sub}</span></span>'
    )


# ── Профиль: карточка «Образ на мне» + строка «Доступ» ───────────────────────────────────────

TOGGLE_START = (
    '<div style="display: flex; align-items: center; gap: 12px; margin-top: 12px; padding: 12px 14px; '
    'background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px">'
)
TOGGLE_ON_ME = "Выключишь, и «Сегодня» покажет образ вещами. Фото останется."
TOGGLE_ENDED = "Сейчас образ вещами: доступ закончился."


def access_row(title, sub, action, href):
    act = f'<span style="flex: none; font-size: 15px; font-weight: 600; color: {ROSE}">{action}</span>' if action else ""
    return (
        f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; min-height: 60px; padding: 10px 10px 10px 14px; '
        f'border-top: 1px solid {LINE}; text-decoration: none; color: {INK}">{two_lines(title, sub)}{act}{CHEV}</a>'
    )


def morning_card(toggle_sub, access):
    return (
        f'<div style="margin-top: 12px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; overflow: hidden">'
        '<div style="display: flex; align-items: center; gap: 12px; padding: 12px 14px">'
        f'{two_lines("Образ на мне каждое утро", toggle_sub)}{switch(True)}</div>{access}</div>'
    )


def replace_toggle(s, card):
    i = s.index(TOGGLE_START)
    j = s.index("</span></span></div>", s.index('role="switch"', i)) + len("</span></span></div>")
    return s[:i] + card + s[j:]


ROW_A = '<a href="Profile.dc.html" style="display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 14px; '
FRIEND_ROW_IN = (
    ROW_A + 'border-top: 1px solid #e6d6dc; text-decoration: none; color: #272128"><span style="flex: 1; font-size: 16px; '
    'line-height: 21px">Позвать подругу</span>'
)
REPLY_DOT = (
    '<span aria-label="Есть ответ" style="width: 8px; height: 8px; border-radius: 4px; background: #d2718e"></span>'
    '<span style="font-size: 15px; color: #6b5e64"></span>'
)
REPLY_TEXT = (
    f'<span style="display: flex; align-items: center; gap: 6px; font-size: 15px; color: {ROSE}"><span aria-hidden="true" '
    'style="width: 8px; height: 8px; border-radius: 4px; background: #d2718e"></span>Есть ответ</span>'
)


def list_fixes(s):
    """«Уведомления» → «Пуши»; «Позвать подругу» — своей группой; «Есть ответ» текстом."""
    s = rep(s, '<span style="flex: 1; font-size: 16px; line-height: 21px">Уведомления</span>',
            '<span style="flex: 1; font-size: 16px; line-height: 21px">Пуши</span>')
    i = s.index(FRIEND_ROW_IN)
    j = s.index("</a>", i) + len("</a>")
    friend = s[i:j].replace("border-top: 1px solid #e6d6dc; ", "")
    s = s[:i] + s[j:]
    k = s.index("</div>", s.index("Написать нам")) + len("</div>")
    group = (
        f'<div style="margin-top: 12px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; '
        f'overflow: hidden">{friend}</div>'
    )
    s = s[:k] + group + s[k:]
    return rep(s, REPLY_DOT, REPLY_TEXT)


BASIC_ROW = access_row("Basic до 12 ноября", "ещё 3 примерки", "Продлить", "AccPayUpgrade.dc.html")
FREE_ROW_ANDROID = access_row("Бесплатный доступ", "Каждое утро на тебе: Basic", "", "AccPay.dc.html")
FREE_ROW_IOS = access_row("Бесплатный доступ", "Образы на тебе в Telegram", "", "AccIosSent.dc.html")


def profile_variant(base, title, toggle_sub, row):
    return list_fixes(replace_toggle(retitle(rd(base), title), morning_card(toggle_sub, row)))


PROFILE = profile_variant("Profile.dc.html", "Профиль", TOGGLE_ON_ME, BASIC_ROW)
BOTTOM = rep(
    profile_variant("ProfileBottom.dc.html", "Профиль: внизу", TOGGLE_ON_ME, BASIC_ROW),
    "margin-top: -250px",
    "margin-top: -340px",
)
PROFILE_IOS = profile_variant("Profile.dc.html", "Профиль: бесплатный, iOS", TOGGLE_ON_ME, FREE_ROW_IOS)
PROFILE_ENDED = profile_variant("Profile.dc.html", "Профиль: доступ закончился", TOGGLE_ENDED, FREE_ROW_ANDROID)

# Без фото: подсказка становится действием, доступ — своей карточкой (выключателя нет).
NOPHOTO_HINT = (
    '<p style="margin: 8px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Образы на тебе появятся, когда будет '
    "фото. Пока «Сегодня» показывает образ вещами.</p>"
)
NOPHOTO = list_fixes(retitle(rd("ProfileNoPhoto.dc.html"), "Профиль: фото нет"))
NOPHOTO = rep(
    NOPHOTO,
    NOPHOTO_HINT,
    NOPHOTO_HINT
    + f'<a href="ProfilePhoto.dc.html" style="align-self: flex-start; display: flex; align-items: center; min-height: 44px; '
    f'padding: 0 4px; text-decoration: none; color: {ROSE}; font-size: 14px; font-weight: 600">Добавить фото ›</a>'
    + f'<div style="margin-top: 4px; background: {SURF}; border: 1px solid {LINE}; border-radius: 16px; overflow: hidden">'
    + FREE_ROW_ANDROID.replace(f"border-top: 1px solid {LINE}; ", "")
    + "</div>",
)

# ── Приватность ──────────────────────────────────────────────────────────────────────────────

PRIV = retitle(rd("ProfilePrivacy.dc.html"), "Данные и приватность")
PRIV = rep(
    PRIV,
    "Фото уходит сервису примерки за рубежом. Выключишь, и примерки остановятся, а фото удалим у нас.",
    "Есть твоё фото: образы примеряю на тебе. Выключишь, и фото, кадры и видео на нём удалю.",
)
ABROAD_OLD = "Стилист, распознавание вещей и доставка уведомлений через Google и Apple. Выключишь, и они перестанут работать."
ABROAD_NEW = (
    "Нить и распознавание вещей (Anthropic), примерка (fashn.ai), пуши (Google и Apple). Выключишь, и всё это "
    "остановится."
)
PRIV = rep(PRIV, ABROAD_OLD, ABROAD_NEW)
ROW_DIV = '<div style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-top: 1px solid #e6d6dc;">'
MOOD_ROW = (
    ROW_DIV
    + two_lines("Моё фото в коллаже", "Мудборд с твоим лицом рисует сервис за рубежом. Выключишь, и коллажи будут без тебя.")
    .replace('<b style="font-size: 15px; line-height: 20px">', '<b style="font-size: 15px; line-height: 20px; font-weight: 600">')
    + switch(True)
    + "</div>"
)
geo_at = PRIV.index(ROW_DIV, PRIV.index(ABROAD_NEW))
PRIV = PRIV[:geo_at] + MOOD_ROW + PRIV[geo_at:]
PRIV = rep(
    PRIV,
    "Код входа и сообщения в боте.</span>",
    "Код входа и сообщения в боте. Выключишь, и бот замолчит, код входа придёт звонком.</span>",
)
di = PRIV.index('<div style="margin-top: 16px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden"><a href="ProfileData.dc.html"')
dj = PRIV.index("</a></div>", di) + len("</a></div>")
PRIV = PRIV[:di] + PRIV[dj:]
PRIV = rep(
    PRIV,
    '<p style="margin: 12px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Основная база и фото хранятся в '
    "России, часть данных по твоему согласию обрабатывают сервисы за рубежом. На запрос ответим в течение 10 рабочих "
    "дней.</p>",
    '<p style="margin: 16px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Основная база и фото хранятся в '
    "России, часть данных по твоему согласию обрабатывают сервисы за рубежом.</p>"
    f'<a href="Profile.dc.html" style="align-self: flex-start; display: flex; align-items: center; min-height: 44px; '
    f'padding: 0 4px; text-decoration: none; color: {ROSE}; font-size: 14px; font-weight: 600">Копию своих данных можно '
    "запросить в «Написать нам» ›</a>",
)


# ── Шторки подтверждения: опасное заливкой, отмена текстом ──────────────────────────────────


def sheet(label, title, main, muted="", link="", primary="", primary_href="", cancel="", cancel_href=""):
    muted_html = f'<p style="margin: 8px 0 0; font-size: 14px; line-height: 20px; color: {MUTED}">{muted}</p>' if muted else ""
    link_html = (
        f'<a href="{link[1]}" style="align-self: flex-start; margin-top: 4px; display: flex; align-items: center; '
        f'min-height: 44px; text-decoration: none; color: {ROSE}; font-size: 14px; font-weight: 600">{link[0]}</a>'
        if link
        else ""
    )
    return (
        '<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.5)"></div>'
        f'<section role="dialog" aria-label="{label}" style="position: absolute; left: 0; right: 0; bottom: 0; '
        f'padding: 10px 24px 34px; background: {SURF}; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; '
        f'background: #d8c9cf"></span><b style="font-size: 20px; line-height: 26px">{title}</b>'
        f'<p style="margin: 8px 0 0; font-size: 16px; line-height: 23px; color: {INK}; text-wrap: pretty">{main}</p>'
        f"{muted_html}{link_html}"
        f'<a href="{primary_href}" style="margin-top: {12 if link else 20}px; height: 56px; display: flex; align-items: center; '
        "justify-content: center; border-radius: 14px; background: #232323; color: #ffffff; text-decoration: none; "
        f'font-size: 16px; font-weight: 600">{primary}</a>'
        f'<a href="{cancel_href}" style="margin-top: 4px; height: 48px; display: flex; align-items: center; '
        f'justify-content: center; color: {MUTED}; text-decoration: none; font-size: 15px; font-weight: 600">{cancel}</a>'
        "</section>"
    )


def with_sheet(s, title, overlay):
    s = retitle(s, title)
    end = s.rfind("</div>", 0, s.rfind("</x-dc>"))
    return s[:end] + overlay + s[end:]


PRIV_OFF = with_sheet(
    PRIV,
    "Данные и приватность: удалить фото",
    sheet(
        "Удалить фото и выключить примерку?",
        "Удалить фото и выключить примерку?",
        "Удалю фото, кадры и видео на нём. Образы останутся, по утрам «Сегодня» покажет образ вещами.",
        "Новое фото можно добавить в любой момент.",
        primary="Удалить фото",
        primary_href="ProfileNoPhoto.dc.html",
        cancel="Оставить",
        cancel_href="ProfilePrivacy.dc.html",
    ),
)
PRIV_ABROAD_OFF = with_sheet(
    PRIV,
    "Данные и приватность: выключить сервисы за рубежом",
    sheet(
        "Выключить сервисы за рубежом?",
        "Выключить сервисы за рубежом?",
        "Перестанут работать Нить, распознавание вещей, примерка, мудборд и пуши.",
        "Шкаф, лента магазинов и мерки останутся. Включить снова можно здесь же.",
        primary="Выключить",
        primary_href="ProfilePrivacy.dc.html",
        cancel="Оставить",
        cancel_href="ProfilePrivacy.dc.html",
    ),
)

DELETE_MUTED = (
    "Аккаунт отключится сразу. 30 дней можно вернуть вход по этому номеру, но удалённое не вернётся. Часть записей храним "
    "дольше, где этого требует закон."
)


def delete_sheet(main):
    return sheet(
        "Удаление аккаунта",
        "Удаление аккаунта",
        main,
        DELETE_MUTED,
        link=("Сначала запросить копию данных ›", "Profile.dc.html"),
        primary="Удалить аккаунт",
        primary_href="Login.dc.html",
        cancel="Не удалять",
        cancel_href="ProfileBottom.dc.html",
    )


DELETE = with_sheet(
    BOTTOM,
    "Удаление аккаунта",
    delete_sheet(
        "Пропадут фото для примерки, образы, Шкаф и сохранённое. Basic до 12 ноября закончится сейчас, вернуть деньги "
        "можно, написав нам."
    ),
)
DELETE_IOS = with_sheet(
    BOTTOM,
    "Удаление аккаунта, iOS",
    delete_sheet("Пропадут фото для примерки, образы, Шкаф и сохранённое. Срок доступа Basic до 12 ноября закончится сейчас."),
)

# Удалить фото: «по силуэту», а не «по размеру»; отмена текстом; подпись выключателя как в профиле.
PHOTO_DEL = retitle(rd("ProfilePhotoDelete.dc.html"), "Профиль: удалить фото")
PHOTO_DEL = rep(PHOTO_DEL, "Выключишь, и «Сегодня» покажет образ вещами</span>", f"{TOGGLE_ON_ME}</span>")
PHOTO_DEL = rep(
    PHOTO_DEL,
    "Образы останутся, просто без кадра. Удалю фото и кадры примерок на нём. Фигура станет готовой моделью по твоему размеру.",
    "Удалю фото, кадры и видео примерок на нём. Образы останутся, будут на готовой фигуре по твоему силуэту.",
)
PHOTO_DEL = rep(
    PHOTO_DEL,
    '<a href="ProfilePhoto.dc.html" style="margin-top: 10px; height: 48px; display: flex; align-items: center; '
    "justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; "
    'text-decoration: none; font-size: 15px; font-weight: 600">Оставить</a>',
    f'<a href="ProfilePhoto.dc.html" style="margin-top: 4px; height: 48px; display: flex; align-items: center; '
    f'justify-content: center; color: {MUTED}; text-decoration: none; font-size: 15px; font-weight: 600">Оставить</a>',
)

OLD_NAV = re.compile(
    r'<div style="position: relative; display: flex; align-items: center; justify-content: center; height: 44px; '
    r'margin: 4px -12px 0"><a href="([^"]*)" aria-label="Назад".*?</a><b style="font-size: 17px; line-height: 22px; '
    r'font-weight: 600">(.*?)</b></div>',
    re.S,
)


def screen_nav(m):
    """Шапка `Screen` приложения (владелец 25.10: центрированная 17 «странно-некрасивая»): «‹» и заголовок
    Unbounded 21/26 слева одной строкой — как на остальном холсте 2.0 (M10⁰, A1)."""
    back, title = m.group(1), m.group(2)
    return (
        '<div style="position: relative; flex: none; display: flex; align-items: center; gap: 8px; padding: 12px 0; '
        f'margin-left: -4px; color: {INK}"><a href="{back}" aria-label="Назад" style="flex: none; width: 24px; height: 32px; '
        'display: flex; align-items: center; color: inherit"><span aria-hidden="true" style="width: 10px; height: 10px; '
        "margin-left: 2px; box-sizing: border-box; border-bottom: 2.5px solid currentColor; border-left: 2.5px solid "
        "currentColor; transform: rotate(45deg)\"></span></a><h1 style=\"margin: 0; font-family: Unbounded, 'Golos Text', "
        "system-ui, sans-serif; font-weight: 800; letter-spacing: -0.6px; font-size: 21px; line-height: 26px; "
        f'white-space: nowrap; color: inherit">{title}</h1></div>'
    )


def with_screen_nav(s):
    s2, n = OLD_NAV.subn(screen_nav, s)
    assert n == 1, n
    return s2


OUT = {
    "Profile.dc.html": PROFILE,
    "ProfileBottom.dc.html": BOTTOM,
    "ProfileIos.dc.html": PROFILE_IOS,
    "ProfileEnded.dc.html": PROFILE_ENDED,
    "ProfileNoPhoto.dc.html": NOPHOTO,
    "ProfilePrivacy.dc.html": PRIV,
    "ProfilePrivacyOff.dc.html": PRIV_OFF,
    "ProfilePrivacyAbroadOff.dc.html": PRIV_ABROAD_OFF,
    "ProfileDelete.dc.html": DELETE,
    "ProfileDeleteIos.dc.html": DELETE_IOS,
    "ProfilePhotoDelete.dc.html": PHOTO_DEL,
}
# Остальные артборды раздела — только шапка: у всех она одна, иначе раздел разъедется.
for name in (
    "ProfileEdit.dc.html",
    "ProfileEditHeight.dc.html",
    "ProfileEditTop.dc.html",
    "ProfileEditBottom.dc.html",
    "ProfileEditShoes.dc.html",
    "ProfilePhoto.dc.html",
    "ProfileDocs.dc.html",
):
    OUT[name] = rd(name)
for name, html in OUT.items():
    wr(name, with_screen_nav(html))

# ── Рамка раздела: карточки «Что видит / Зачем / Дальше» ────────────────────────────────────

LAB = f'<span style="display: block; font-size: 12px; line-height: 16px; font-weight: 700; color: {ROSE}">'


def card(title, sees, why, nxt, left, top):
    return (
        f'<div style="position: absolute; left: {left}px; top: {top}px; width: 300px; box-sizing: border-box; '
        f'padding: 16px 18px 18px; background: {SURF}; border-radius: 16px; color: {INK}"><b style="display: block; '
        f'font-size: 18px; line-height: 24px">{title}</b><p style="margin: 10px 0 0; font-size: 15px; line-height: 21px">'
        f'{LAB}Что видит</span>{sees}</p><p style="margin: 10px 0 0; font-size: 15px; line-height: 21px">{LAB}Зачем</span>'
        f'{why}</p><p style="margin: 10px 0 0; font-size: 15px; line-height: 21px">{LAB}Дальше</span>{nxt}</p></div>'
    )


def card_at(left, top):
    return (left, top)


ROW_TOP = {0: 316, 1: 1520, 2: 2724}


def pos(col, row):
    return 120 + col * 750 + 390 + 24, ROW_TOP[row]


CARDS = {
    "Профиль": (
        "Профиль",
        "Её фото героем во всю ширину, имя крупно на кадре, «Заменить» стеклом; мерки сеткой; карточка акцентом «Образ "
        "на мне каждое утро» с «Basic до 12 ноября · ещё 3 примерки» и «Продлить»; настройки одним списком.",
        "Она в центре экрана, главная ценность 2.0 — единственная заливка (impeccable bolder, владелец 25.10: «берём»).",
        "«Продлить»: Android A1′, iOS сразу в Telegram.",
        0, 0,
    ),
    "Низ профиля": (
        "Низ профиля",
        "«Настройки» одним списком, «Помощь» с «Написать нам», «Позвать подругу» карточкой, «Выйти», серым «Удалить "
        "аккаунт» и версия.",
        "Опасное спрятано вниз, не рядом с частыми строками.",
        "«Удалить аккаунт»: шторка 15е.",
        1, 0,
    ),
    "Фото нет": (
        "Фото нет",
        "На месте кадра пунктир с именем, «Фото в полный рост» и кнопкой «Добавить фото»; «Указать» у пустых мерок; в "
        "карточке акцентом выключателя нет — «Появится, когда будет фото».",
        "Без фото образа на ней не будет: подсказка ведёт к действию, а не висит текстом.",
        "«Добавить фото»: 15в.",
        2, 0,
    ),
    "Данные и приватность": (
        "Данные и приватность",
        "Пять переключателей с последствиями: примерка на фото, сервисы за рубежом с получателями, фото в коллаже, "
        "геолокация, Telegram. Внизу где хранятся данные и «Копию своих данных можно запросить в «Написать нам»».",
        "Согласие называет реальных получателей; отзыв не сложнее выдачи (152-ФЗ).",
        "Выключение примерки: 15г′; сервисов за рубежом: 15г″.",
        1, 2,
    ),
    "Выключить примерку": (
        "Удалить фото",
        "«Удалить фото и выключить примерку?»: что удалится (фото, кадры, видео), что останется. «Удалить фото» "
        "графитом, «Оставить» текстом.",
        "«Примерка на моём фото» = есть фото (владелец 23.10); опасное не того же вида, что отмена.",
        "Удалить: профиль без фото 15б.",
        2, 2,
    ),
    "Удаление аккаунта": (
        "Удаление аккаунта",
        "Что пропадёт, «Basic до 12 ноября закончится сейчас, вернуть деньги можно, написав нам», 30 дней на возврат входа, "
        "«Сначала запросить копию данных ›». «Удалить аккаунт» графитом, «Не удалять» текстом.",
        "Срок доступа при удалении сгорает (владелец 23.10), говорим это до нажатия.",
        "На iOS — 15е′ без слов про деньги.",
        4, 2,
    ),
}
NEW_CARDS = [
    card(
        "Профиль, iOS бесплатный",
        "В карточке акцентом «Бесплатный доступ · Образы на тебе в Telegram», справа только стрелка.",
        "На iOS ни цен, ни слов про оплату (волна 6).",
        "Тап: сразу в Telegram.",
        *pos(3, 0),
    ),
    card(
        "Доступ закончился",
        "В карточке акцентом «Сейчас образ вещами: доступ закончился.», ниже «Бесплатный доступ · Каждое утро на тебе: "
        "Basic».",
        "Включённый выключатель без образа на ней не выглядит сбоем.",
        "Тап по доступу: A1.",
        *pos(4, 0),
    ),
    card(
        "Удалить фото (из 15в)",
        "Та же шторка, что в 15г′: «по твоему силуэту», «Оставить» текстом.",
        "Силуэт, а не размер: фигура выбирается силуэтом (решение владельца).",
        "Удалить: 15б.",
        *pos(5, 2),
    ),
    card(
        "Выключить сервисы за рубежом",
        "Список того, что перестанет работать: Нить, распознавание вещей, примерка, мудборд, пуши; что останется.",
        "Самый тяжёлый переключатель: один тап выключает половину приложения (ux).",
        "Выключить: токены пушей удаляются, Higgsfield получает просьбы об удалении.",
        *pos(6, 2),
    ),
    card(
        "Удаление аккаунта, iOS",
        "«Срок доступа Basic до 12 ноября закончится сейчас», без слов про деньги.",
        "На iOS ни цен, ни оплаты; возврат по запросу в «Написать нам».",
        "Как 15е.",
        *pos(7, 2),
    ),
]

flow = rd("FlowProfile.dc.html")
for old_title, (title, sees, why, nxt, col, row) in CARDS.items():
    i = flow.index(f">{old_title}</b>")
    a = flow.rfind('<div style="position: absolute', 0, i)
    b = flow.index("</div>", flow.index(">Дальше</span>", i)) + len("</div>")
    flow = flow[:a] + card(title, sees, why, nxt, *pos(col, row)) + flow[b:]
# «Запросить мои данные» снят (владелец 23.10: без отдельного экрана).
i = flow.index(">Запросить мои данные</b>")
a = flow.rfind('<div style="position: absolute', 0, i)
b = flow.index("</div>", flow.index(">Дальше</span>", i)) + len("</div>")
flow = flow[:a] + flow[b:]
FX, FY, OLD_W = -120, 23140, 3954
FW = 120 + 7 * 750 + 390 + 24 + 300 + 120
flow = flow.replace(f"{OLD_W}px", f"{FW}px").replace(f'"width":{OLD_W}', f'"width":{FW}')
end = flow.rfind("</div>", 0, flow.rfind("</x-dc>"))  # корень рамки
flow = flow[:end] + "\n".join(NEW_CARDS) + "\n" + flow[end:]
wr("FlowProfile.dc.html", flow)

# ── canvas.json ─────────────────────────────────────────────────────────────────────────────

cpath = os.path.join(root, "canvas.json")
c = json.load(open(cpath, encoding="utf-8"))
for name in ("ProfileData.dc.html",):
    c["boards"].pop(name, None)
    if name in c["order"]:
        c["order"].remove(name)
    if os.path.exists(os.path.join(root, name)):
        os.remove(os.path.join(root, name))
c["boards"]["FlowProfile.dc.html"]["w"] = FW
ROW_Y = {0: 23440, 1: 24644, 2: 25848}
PLACE = {
    "ProfileIos.dc.html": ("15ᵢ · Профиль, iOS бесплатный", 3, 0),
    "ProfileEnded.dc.html": ("15⁗ · Доступ закончился", 4, 0),
    "ProfilePhotoDelete.dc.html": ("15в′ · Удалить фото?", 5, 2),
    "ProfilePrivacyAbroadOff.dc.html": ("15г″ · Выключить сервисы за рубежом", 6, 2),
    "ProfileDeleteIos.dc.html": ("15е′ · Удаление аккаунта, iOS", 7, 2),
}
for name, (title, col, row) in PLACE.items():
    x, y = col * 750, ROW_Y[row]
    taken = [
        k
        for k, b in c["boards"].items()
        if k not in (name, "FlowProfile.dc.html")
        and not k.startswith("Flow")
        and x < b["x"] + b["w"]
        and b["x"] < x + 390
        and y < b["y"] + b["h"]
        and b["y"] < y + 844
    ]
    assert not taken, f"{name}: место занято {taken}"
    c["boards"][name] = {"h": 844, "is_interactive": True, "title": title, "w": 390, "x": x, "y": y}
    if name not in c["order"]:
        c["order"].append(name)
for k in c["boards"]:
    if k.startswith("Flow") and k != "FlowProfile.dc.html":
        b = c["boards"][k]
        assert not (FX < b["x"] + b["w"] and b["x"] < FX + FW and FY < b["y"] + b["h"] and b["y"] < FY + 3692), (
            f"рамка профиля задевает {k}"
        )
json.dump(c, open(cpath, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("ok", len(OUT), "boards")
