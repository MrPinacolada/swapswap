"""Макеты шагов 2–3 (вход «с чем носить», лимит в чате) из существующих артбордов холста.

Запуск: python3 build_mockups.py. Пишет Ask*.dc.html в папку исходников холста и добавляет их в
canvas.json отдельным рядом (бэкап canvas.json кладётся рядом). Ничего существующего не меняет.
"""

import json
import pathlib
import shutil

SRC = pathlib.Path(__file__).resolve().parents[1] / "new-accent-2026-10-13/canvas-src/swapnew/project"


def load(name: str) -> str:
    return (SRC / name).read_text()


def sub(s: str, old: str, new: str) -> str:
    assert s.count(old) == 1, (old[:70], s.count(old))
    return s.replace(old, new)


def cut(s: str, start: str, end: str, new: str) -> str:
    i = s.index(start)
    j = s.index(end, i)
    return s[:i] + new + s[j:]


def title(s: str, t: str) -> str:
    return cut(s, "<title>", "</title>", f"<title>{t}")


def nit(size: int) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 40 40" aria-hidden="true" style="flex: none; display: block">'
        '<circle cx="20" cy="20" r="20" fill="#9b3a57"></circle>'
        '<path d="M10.5 30.5 L26.5 12.5" stroke="#fdf7f9" stroke-width="2.1" stroke-linecap="round"></path>'
        '<ellipse cx="25.6" cy="13.6" rx="1.05" ry="2.3" transform="rotate(41.6 25.6 13.6)" fill="#9b3a57" stroke="#fdf7f9" stroke-width="1.2"></ellipse>'
        '<path d="M25.6 13.6 C 31 9.5, 35.5 15.5, 31 19 C 26.5 22.5, 22 28, 26.5 30.5 C 30.5 32.5, 33.5 28, 30.5 26" fill="none" stroke="#f3dde4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg>'
    )


CHIP = ('<button type="button" style="flex: none; height: 40px; padding: 0 16px; border: 0; border-radius: 20px; '
        'background: {bg}; color: {fg}; font: inherit; font-size: 14px; font-weight: 600; white-space: nowrap">{t}</button>')


def chips(items: list[str], first_dark: bool = False) -> str:
    out = []
    for i, t in enumerate(items):
        dark = first_dark and i == 0
        out.append(CHIP.format(bg="#272128" if dark else "#f3dde4", fg="#fdf7f9" if dark else "#272128", t=t))
    return "".join(out)


OUT: dict[str, tuple[str, str]] = {}

# 1. Лимит в чате Нити ───────────────────────────────────────────────────────────────────────────
s = title(load("StylistLimit.dc.html"), "Нить: на сегодня ответы закончились")
s = sub(s, "Что надеть на свидание в пятницу?", "С чем носить серую юбку?")
s = sub(s, "Живые ответы на этот период закончились. Быстрые вопросы работают.",
        "С белой рубашкой и лоферами, сверху пальто. Два образа выше, второй теплее.")
s = cut(s, '<div role="group" aria-label="Быстрые вопросы"', '<div style="flex: none; display: flex; align-items: flex-end; gap: 8px; padding: 8px 16px 34px">',
        '<div style="flex: none; margin: 8px 16px 0; padding: 12px 12px 12px 16px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; display: flex; align-items: center; gap: 12px">'
        '<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px; font-weight: 600">Нить снова ответит завтра</b>'
        '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Быстрые вопросы работают и сейчас</span></span>'
        '<a href="AccPayStylist.dc.html" style="flex: none; height: 44px; padding: 0 16px; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 15px; font-weight: 600; display: flex; align-items: center">Открыть сейчас</a></div>'
        '<div role="group" aria-label="Быстрые вопросы" style="position: relative; flex: none; display: flex; gap: 8px; padding: 8px 32px 0 16px; overflow: hidden; ">'
        + chips(["Попроще", "Теплее", "В офис", "Только из моего"])
        + '<span aria-hidden="true" style="position: absolute; right: 0; top: 8px; bottom: 0; width: 32px; background: linear-gradient(90deg, rgba(244,235,239,0), #f4ebef)"></span></div>')
s = sub(s, 'font-size: 15px; line-height: 20px; color: #6b5e64">Спросить Нить</div>',
        'font-size: 15px; line-height: 20px; color: #a3959b; opacity: .8" aria-disabled="true">А если будет дождь?</div>')
OUT["AskNitLimit.dc.html"] = ("Д1 · Нить: лимит на сегодня", s)

# 2. «Сегодня»: поле вопроса в блоке под образом (вариант А) ─────────────────────────────────────
s = title(load("TodayScroll.dc.html"), "Сегодня: спроси, с чем носить (в блоке)")
s = cut(s, '<a href="StylistFromToday.dc.html"', '<nav aria-label="Разделы"',
        '<a href="AskNitStart.dc.html" aria-label="Спросить Нить" style="margin-top: 16px; height: 56px; box-sizing: border-box; display: flex; align-items: center; gap: 10px; padding: 0 8px 0 10px; border-radius: 28px; background: #fdf7f9; box-shadow: inset 0 0 0 1.5px #e6d6dc; text-decoration: none; color: #272128">'
        + nit(36) +
        '<span style="flex: 1; min-width: 0; font-size: 16px; line-height: 21px; color: #6b5e64">Спроси, с чем носить…</span>'
        '<span aria-hidden="true" style="flex: none; width: 40px; height: 40px; border-radius: 20px; background: #232323; display: flex; align-items: center; justify-content: center; color: #ffffff; font-size: 19px; font-weight: 700">↑</span></a>'
        '<div role="group" aria-label="Быстрые вопросы" style="display: flex; gap: 8px; margin: 10px -24px 0 0; overflow: hidden">'
        + chips(["Про этот образ", "С чем носить вещь", "Что надеть завтра"]).replace("#f3dde4", "#ece0e5")
        + "</div>\n")
OUT["AskTodayBlock.dc.html"] = ("Д2а · Сегодня: вопрос в блоке под образом", s)

# 3. «Сегодня»: вход на самом кадре (вариант Б) ──────────────────────────────────────────────────
s = title(load("Today.dc.html"), "Сегодня: спроси, с чем носить (на кадре)")
s = sub(s, '<section aria-label="Образ на сегодня"',
        '<a href="AskNitStart.dc.html" aria-label="Спросить Нить, с чем носить" style="position: absolute; right: 16px; top: 108px; height: 44px; box-sizing: border-box; padding: 0 14px 0 4px; border-radius: 22px; background: rgba(20,17,19,.5); color: #ffffff; text-decoration: none; display: flex; align-items: center; gap: 8px; font-size: 14px; line-height: 18px; font-weight: 600">'
        + nit(36) + 'С чем носить?</a>\n<section aria-label="Образ на сегодня"')
OUT["AskTodayHero.dc.html"] = ("Д2б · Сегодня: вопрос на кадре", s)

# 4. Карточка товара: «С чем носить» ─────────────────────────────────────────────────────────────
s = title(load("ShopItemCard.dc.html"), "Товар: с чем носить")
s = sub(s, "margin-top: 4px; height: 456px;", "margin-top: 4px; height: 420px;")
s = cut(s, '<a href="FeedSimilar.dc.html"', "</div>\n<div style=\"display: grid; grid-template-columns: minmax(0, 1.5fr)",
        '</div><div style="display: flex; align-items: center; justify-content: space-between; min-height: 44px; border-top: 1px solid #e6d6dc">'
        '<a href="AskNitProduct.dc.html" style="display: flex; align-items: center; gap: 8px; min-height: 44px; font-size: 15px; font-weight: 600; color: #272128; text-decoration: none">'
        + nit(24) + 'С чем носить ›</a>'
        '<a href="FeedSimilar.dc.html" style="display: flex; align-items: center; min-height: 44px; padding-left: 12px; font-size: 14px; font-weight: 600; color: #9b3a57; text-decoration: none">Похожие ›</a>')
OUT["AskProduct.dc.html"] = ("Д3 · Товар: «С чем носить»", s)

# 5. Нить: первая подсказка ──────────────────────────────────────────────────────────────────────
s = title(load("Stylist.dc.html"), "Нить: первая подсказка «С чем носить»")
s = cut(s, '<button type="button" style="flex: none; height: 40px;', '<span aria-hidden="true" style="position: absolute; right: 0; top: 8px;',
        chips(["С чем носить…", "Что надеть завтра", "Чего не хватает в Шкафу", "Образ на выходные"], first_dark=True))
OUT["AskNitStart.dc.html"] = ("Д4 · Нить: первая подсказка", s)

# 6. Шторка выбора вещи ──────────────────────────────────────────────────────────────────────────
THUMBS = [("589f71fb2d87bc72341f75c5ebad2786", "Свитер"), ("0a72ec68ce7fc08c12c021117d674344", "Пальто"),
          ("7a7d4e8902affcbe94724a98df56770a", "Джинсы")]
tiles = "".join(
    f'<a href="StylistFromItem.dc.html" style="display: flex; flex-direction: column; gap: 6px; text-decoration: none; color: #272128">'
    f'<span style="height: 132px; border-radius: 14px; overflow: hidden; background: #f4ebef"><img src="/_blob/{b}" alt="" style="width: 100%; height: 100%; object-fit: cover"></span>'
    f'<span style="font-size: 13px; line-height: 17px; font-weight: 600">{n}</span></a>'
    for b, n in THUMBS)
head = load("ItemCard.dc.html")
s = title(head, "Нить: с чем носить, выбор вещи")
s = sub(s, '<dc-import name="Wardrobe" hint-size="390px,844px"></dc-import>', '<dc-import name="AskNitStart" hint-size="390px,844px"></dc-import>')
s = sub(s, '<a href="Wardrobe.dc.html" aria-label="Закрыть"', '<a href="AskNitStart.dc.html" aria-label="Закрыть"')
s = cut(s, '<section role="dialog"', "</section>",
        '<section role="dialog" aria-label="С чем носить" style="position: absolute; left: 0; right: 0; bottom: 0; top: 300px; box-sizing: border-box; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span style="align-self: center; width: 36px; height: 4px; border-radius: 2px; background: #d9c6ce"></span>'
        '<b style="margin-top: 18px; font-size: 22px; line-height: 28px">С чем носить?</b>'
        '<span style="margin-top: 2px; font-size: 14px; line-height: 20px; color: #6b5e64">Покажи вещь, соберу с ней образы</span>'
        '<div style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 8px; margin-top: 16px">'
        '<a href="StylistPhoto.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Снять вещь</a>'
        '<a href="StylistAttach.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 16px; font-weight: 600">Фото из галереи</a></div>'
        '<b style="margin-top: 22px; font-size: 16px; line-height: 21px">Из Шкафа</b>'
        f'<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 10px">{tiles}</div>'
        '<a href="WardrobeShop.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: auto; min-height: 52px; border-top: 1px solid #e6d6dc; text-decoration: none; color: #272128"><b style="font-size: 15px; line-height: 20px">Из сохранённого в магазинах</b>'
        '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: #6b5e64; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg></a>')
OUT["AskNitPick.dc.html"] = ("Д5 · Нить: выбор вещи", s)

# 7. Нить при пустом Шкафе ───────────────────────────────────────────────────────────────────────
s = title(load("Stylist.dc.html"), "Нить: Шкаф пуст")
s = sub(s, "ИИ-стилист. Вижу твой Шкаф, сохранённое в магазинах и мерки из профиля. Подскажу, что надеть, с чем носить и чего не хватает.",
        "ИИ-стилист. Пришли фото вещи, и я покажу, с чем её носить. Шкаф пока пуст, поэтому собираю образы из магазинов.")
s = sub(s, '<p style="margin: 8px 0 0; font-size: 13px; line-height: 18px; color: #6b5e64">Про фигуру, питание и здоровье не советую.</p>',
        '<a href="StylistAttach.dc.html" style="margin-top: 18px; align-self: stretch; height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Прислать фото вещи</a>'
        '<p style="margin: 12px 0 0; font-size: 13px; line-height: 18px; color: #6b5e64">Про фигуру, питание и здоровье не советую.</p>')
s = cut(s, '<button type="button" style="flex: none; height: 40px;', '<span aria-hidden="true" style="position: absolute; right: 0; top: 8px;',
        chips(["Что надеть завтра", "Образ на выходные", "База на осень"]))
OUT["AskNitEmpty.dc.html"] = ("Д6 · Нить: Шкаф пуст", s)

# 8. Карточка только что добавленной вещи ───────────────────────────────────────────────────────
s = title(load("ItemCard.dc.html"), "Вещь добавлена: показать, с чем носить")
s = cut(s, '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Была в 3 образах</span>', '<a href="FeedQuery.dc.html"',
        '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Пока ни в одном образе</span>'
        '<a href="StylistFromItem.dc.html" style="margin-top: 12px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 10px; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">'
        + nit(28) + 'Показать, с чем носить</a>')
OUT["AskItemAdded.dc.html"] = ("Д7 · Вещь добавлена", s)

# AskNitProduct: Нить открыта из карточки товара, товар в начале ответа — берём готовый «из вещи».
s = title(load("StylistFromItem.dc.html"), "Нить: вопрос про товар магазина")
OUT["AskNitProduct.dc.html"] = ("Д3′ · Нить: вопрос про товар (как из вещи Шкафа)", s)

for name, (_t, body) in OUT.items():
    (SRC / name).write_text(body)

canvas_path = SRC / "canvas.json"
canvas = json.loads(canvas_path.read_text())
if not all(n in canvas["boards"] for n in OUT):
    shutil.copy(canvas_path, SRC / "canvas.backup-2026-11-16.json")
Y, X0, STEP = 54900, 0, 470
ORDER = ["AskTodayBlock.dc.html", "AskTodayHero.dc.html", "AskNitStart.dc.html", "AskNitPick.dc.html", "AskNitEmpty.dc.html",
         "AskProduct.dc.html", "AskNitProduct.dc.html", "AskItemAdded.dc.html", "AskNitLimit.dc.html"]
for i, name in enumerate(ORDER):
    canvas["boards"][name] = {"x": X0 + i * STEP, "y": Y, "w": 390, "h": 844, "title": OUT[name][0]}
    if name not in canvas["order"]:
        canvas["order"].append(name)
canvas["notes"]["ask_title"] = {"x": 0, "y": Y - 190, "text": "Спрос: вход «с чем носить» и мягкий лимит", "kind": "title1", "maxW": 1400}
canvas["notes"]["ask_sub"] = {
    "x": 0, "y": Y - 110, "kind": "body", "maxW": 1500,
    "text": "Макеты 16.11.2026 к SPEC-0-1 (шаги 2–3). Д2а и Д2б — два варианта входа на «Сегодня», выбрать один. Остальные собраны из существующих экранов, новых деталей нет.",
}
canvas_path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1))
print("ok", len(OUT), "boards at y", Y)
