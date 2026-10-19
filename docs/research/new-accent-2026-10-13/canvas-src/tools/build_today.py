# Главный экран «Сегодня»: день 1 (8–8в), состояния (9–9з), шторка «+ Вещь», подписанный «+» во всех навбарах.
import re, sys, glob, os
P = sys.argv[1] + '/project/'
B = lambda h: '/_blob/' + h
TRY, MOOD = B('3dabc10d9ef8d613548a5db428c94e77'), B('6e7d04ae7de5ece1dd69dce2001edab5')
SW, JE, CO = B('589f71fb2d87bc72341f75c5ebad2786'), B('7a7d4e8902affcbe94724a98df56770a'), B('0a72ec68ce7fc08c12c021117d674344')
DR, SN, BG = B('a956b220fa45aaa35e527409d83d8c89'), B('792fab438d94d35c2989830ebb2f2799'), B('f458f0d800ba983fb410c173e8e2d6ef')
UNB = "font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; letter-spacing: -0.02em"
SHADOW = 'box-shadow: 0 2px 6px rgba(44,42,38,.06), 0 24px 50px -20px rgba(124,51,80,.28)'
ROOT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 84px; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
CSS = ('.ob-pulse{animation:ob-pulse 1.4s ease-in-out infinite}\n@keyframes ob-pulse{0%,100%{opacity:.35}50%{opacity:1}}\n'
       '@media (prefers-reduced-motion: reduce){.ob-pulse{animation:none}}\n')

def page(title, body, root=ROOT):
    return f'''<!doctype html>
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
{CSS}</style>
</helmet>
<div style="{root}">
{body}
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":390,"height":844}}}}'>
class Component extends DCLogic {{
  renderVals() {{
    return {{}};
  }}
}}
</script>
</body>
</html>
'''

ICON = {
 'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
 'hanger': '<path d="M9.8 5a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 15.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 8.5"/>',
 'prism': '<path d="M10 4l6.5 15h-13Z"/><path d="M1.5 12.5h5.2M14 11l8-3M14.6 13l7.4 0.5M15.3 15l6.2 3.5"/>',
 'bag': '<path d="M5 8h14l-1.1 12H6.1L5 8Z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/>',
 'cam': '<path d="M4 8h3l2-3h6l2 3h3v11H4Z"/><circle cx="12" cy="13" r="3.5"/>',
 'img': '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="M4 17l5-4.5 4 3.5 3-2.5 4.5 3.5"/>',
 'heart': '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"/>',
 'cal': '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
 'chev': '<path d="M9 6l6 6-6 6"/>',
 'x': '<path d="M6 6l12 12M18 6L6 18"/>',
 'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
}
def ic(name, size=24, color='currentColor', w=1.8):
    return f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {color}; stroke-width: {w}; stroke-linecap: round; stroke-linejoin: round">{ICON[name]}</svg>'

PLUS_LIGHT = '<a href="AddSheet.dc.html" aria-label="Добавить вещь" style="position: relative; display: block; min-height: 48px; text-decoration: none"><span style="position: absolute; left: 50%; top: -38px; width: 58px; height: 58px; margin-left: -29px; border-radius: 29px; background: #f4ebef"></span><span style="position: absolute; left: 50%; top: -34px; width: 50px; height: 50px; margin-left: -25px; box-sizing: border-box; border: 3px solid #fdf7f9; border-radius: 25px; background: #232323; display: flex; align-items: center; justify-content: center"><svg width="26" height="26" viewBox="0 0 512 512" aria-hidden="true" style="fill: #fdf7f9"><path transform="matrix(1 0 0 -1 0 447.6)" d="M193 414Q196 417 208 413Q228 408 255.5 407.5Q283 407 303 413Q315 417 318 414Q321 411 318 401Q314 384 301.5 371.5Q289 359 271 354Q256 350 241 354Q223 359 210.5 371.5Q198 384 194 401Q191 411 193 414ZM99 384Q99 384 99 384Q156 403 157 404Q159 404 160.5 401.5Q162 399 163 393Q169 367 188.0 348.0Q207 329 234 322Q255 317 276 322Q303 328 322.5 347.0Q342 366 349 393Q351 402 353.0 403.0Q355 404 419.0 381.5Q483 359 486 358Q496 354 496 343Q496 340 487.5 295.0Q479 250 477 248Q474 242 468 240Q465 239 439.5 236.0Q414 233 412.0 231.0Q410 229 410.0 224.0Q410 219 413 100Q416 3 416.0 -10.0Q416 -23 412.0 -27.0Q408 -31 392.0 -31.5Q376 -32 256.0 -32.0Q136 -32 120.0 -31.5Q104 -31 100.0 -27.0Q96 -23 96.0 -10.0Q96 3 99 100Q102 219 102.0 224.0Q102 229 100.0 231.0Q98 233 72.5 236.0Q47 239 44 240Q38 242 35 248Q33 250 24.5 295.0Q16 340 16 343Q16 354 33 360Q42 364 99 384Z"/></svg><span style="position: absolute; left: 50%; top: 50%; border-radius: 1px; background: #232323; width: 10px; height: 2px; margin: 2px 0 0 -5px"></span><span style="position: absolute; left: 50%; top: 50%; border-radius: 1px; background: #232323; width: 2px; height: 10px; margin: -2px 0 0 -1px"></span></span></a>'
PLUS_DARK = '<a href="AddSheet.dc.html" aria-label="Добавить вещь" style="position: relative; display: block; min-height: 48px; text-decoration: none"><span style="position: absolute; left: 50%; top: -34px; width: 50px; height: 50px; margin-left: -25px; box-sizing: border-box; border: 3px solid #141113; border-radius: 25px; background: #fdf7f9; display: flex; align-items: center; justify-content: center"><svg width="26" height="26" viewBox="0 0 512 512" aria-hidden="true" style="fill: #232323"><path transform="matrix(1 0 0 -1 0 447.6)" d="M193 414Q196 417 208 413Q228 408 255.5 407.5Q283 407 303 413Q315 417 318 414Q321 411 318 401Q314 384 301.5 371.5Q289 359 271 354Q256 350 241 354Q223 359 210.5 371.5Q198 384 194 401Q191 411 193 414ZM99 384Q99 384 99 384Q156 403 157 404Q159 404 160.5 401.5Q162 399 163 393Q169 367 188.0 348.0Q207 329 234 322Q255 317 276 322Q303 328 322.5 347.0Q342 366 349 393Q351 402 353.0 403.0Q355 404 419.0 381.5Q483 359 486 358Q496 354 496 343Q496 340 487.5 295.0Q479 250 477 248Q474 242 468 240Q465 239 439.5 236.0Q414 233 412.0 231.0Q410 229 410.0 224.0Q410 219 413 100Q416 3 416.0 -10.0Q416 -23 412.0 -27.0Q408 -31 392.0 -31.5Q376 -32 256.0 -32.0Q136 -32 120.0 -31.5Q104 -31 100.0 -27.0Q96 -23 96.0 -10.0Q96 3 99 100Q102 219 102.0 224.0Q102 229 100.0 231.0Q98 233 72.5 236.0Q47 239 44 240Q38 242 35 248Q33 250 24.5 295.0Q16 340 16 343Q16 354 33 360Q42 364 99 384Z"/></svg><span style="position: absolute; left: 50%; top: 50%; border-radius: 1px; background: #fdf7f9; width: 10px; height: 2px; margin: 2px 0 0 -5px"></span><span style="position: absolute; left: 50%; top: 50%; border-radius: 1px; background: #fdf7f9; width: 2px; height: 10px; margin: -2px 0 0 -1px"></span></span></a>'

def nav(self_file):
    def tab(href, icon, label, cur):
        c, wgt, ac = ('#9b3a57', 700, ' aria-current="page"') if cur else ('#6b5e64', 500, '')
        return (f'<a href="{href}"{ac} style="display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; min-height: 48px; text-decoration: none; color: {c}; font-size: 12px; line-height: 14px; font-weight: {wgt}">{ic(icon)}{label}</a>')
    return ('<nav aria-label="Разделы" style="position: absolute; left: 0; right: 0; bottom: 0; height: 84px; box-sizing: border-box; padding: 6px 8px 24px; background: #fdf7f9; border-top: 1px solid #e6d6dc; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); align-items: start">\n'
            + tab(self_file, 'sun', 'Сегодня', True) + '\n' + tab('Wardrobe.dc.html', 'hanger', 'Шкаф', False) + '\n' + PLUS_LIGHT + '\n'
            + tab('Prisms.dc.html', 'prism', 'Стиль', False) + '\n' + tab('Feed.dc.html', 'bag', 'Магазины', False) + '\n</nav>')

def header(sub):
    return ('<div style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 8px">'
            f'<div style="display: flex; flex-direction: column; gap: 2px"><h1 style="margin: 0; {UNB}; font-size: 22px; line-height: 26px">Сегодня</h1>'
            f'<p style="margin: 0; font-size: 14px; line-height: 20px; color: #6b5e64">{sub}</p></div>'
            f'<button type="button" aria-label="Профиль" style="flex: none; width: 44px; height: 44px; border-radius: 22px; border: 0; background: #ece0e5; display: flex; align-items: center; justify-content: center">{ic("user", 22, "#272128", 1.7)}</button></div>')
D1, D2, DW = 'Вторник, 14 октября · Казань, +8°, дождь', 'Среда, 15 октября · Казань, +8°, дождь', 'Вторник, 21 октября · Казань, +6°, дождь'

AVATAR = '<span style="flex: none; width: 32px; height: 32px; border-radius: 16px; background: #9b3a57; color: #f4efe4; display: flex; align-items: center; justify-content: center">' + ic('prism', 18, '#f4efe4') + '</span>'
def thumbs(srcs, w=32, h=40, pos=None):
    out = []
    for i, s in enumerate(srcs):
        ml = '' if i == 0 else 'margin-left: -10px; '
        op = f' object-position: {pos};' if (pos and i == 0) else ''
        out.append(f'<img src="{s}" alt="" style="{ml}width: {w}px; height: {h}px; border-radius: 8px; object-fit: cover;{op} box-shadow: 0 0 0 2px #fdf7f9">')
    return '<span style="flex: none; display: flex">' + ''.join(out) + '</span>'
def dashed(sym='plus'):
    inner = '<path d="M12 5v14M5 12h14"/>'
    return f'<span style="flex: none; width: 32px; height: 40px; box-sizing: border-box; border: 1.5px dashed #b9a6ae; border-radius: 8px; display: flex; align-items: center; justify-content: center"><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #272128; stroke-width: 2; stroke-linecap: round">{inner}</svg></span>'
CALTILE = f'<span style="flex: none; width: 32px; height: 40px; border-radius: 8px; background: #ece0e5; display: flex; align-items: center; justify-content: center">{ic("cal", 18, "#9b3a57")}</span>'

def row(href, lead, title, sub, trail=None):
    trail = trail if trail is not None else ic('chev', 18, '#6b5e64', 2)
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; margin-top: 10px; min-height: 64px; box-sizing: border-box; padding: 10px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">'
            f'{lead}<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">{title}</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span>{trail}</a>')

def collage(items, chip):
    n = len(items)
    cols = 'minmax(0, 1.25fr) minmax(0, 1fr)' if n == 3 else 'minmax(0, 1.25fr) minmax(0, 1fr) minmax(0, 1fr)'
    cells = []
    for i, (src, alt, own) in enumerate(items):
        area = 'grid-row: 1 / 3; ' if i == 0 else ('grid-column: 2 / 4; ' if (n == 4 and i == 3) else '')
        tag = '<span style="position: absolute; left: 6px; top: 6px; padding: 2px 8px 3px; border-radius: 999px; background: #272128; color: #fdf7f9; font-size: 12px; line-height: 16px; font-weight: 600">Твоя</span>' if own else ''
        cells.append(f'<span style="{area}position: relative; border-radius: 12px; overflow: hidden"><img src="{src}" alt="{alt}" style="width: 100%; height: 100%; object-fit: cover">{tag}</span>')
    return (f'<div style="position: relative; display: grid; grid-template-columns: {cols}; grid-template-rows: repeat(2, minmax(0, 1fr)); gap: 6px; height: 188px; box-sizing: border-box; padding: 8px; background: #ece0e5; border-radius: 18px">'
            + ''.join(cells) +
            f'<span style="position: absolute; left: 14px; bottom: 14px; padding: 4px 10px 5px; border-radius: 999px; background: rgba(253,247,249,.94); font-size: 12px; line-height: 16px; font-weight: 600">{chip}</span></div>')

def chips_prisms(active='Мой стиль'):
    out = []
    for n in ['Мой стиль', 'Тихая роскошь', 'Звёзды']:
        on = n == active
        st = 'background: #272128; color: #fdf7f9' if on else 'background: #ece0e5; color: #272128'
        out.append(f'<button type="button" role="tab" aria-selected="{"true" if on else "false"}" style="flex: none; height: 36px; padding: 0 14px; border: 0; border-radius: 999px; {st}; font: inherit; font-size: 14px; font-weight: 600">{n}</button>')
    return '<div role="tablist" aria-label="Призма" style="display: flex; gap: 6px; margin-bottom: 10px; overflow: hidden">' + ''.join(out) + '</div>'

def btn_primary(t, href, extra=''): return f'<a href="{href}" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600{extra}">{t}</a>'
def btn_secondary(t, href, h=56): return f'<a href="{href}" style="height: {h}px; display: flex; align-items: center; justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #9b3a57; color: #9b3a57; text-decoration: none; font-size: 16px; font-weight: 600">{t}</a>'

def plate(items, chip, title, comp, why=None, buttons=None, prisms=None, badge=None):
    head_r = f'<span style="flex: none; padding: 3px 10px 4px; border-radius: 999px; background: #ece0e5; color: #9b3a57; font-size: 12px; line-height: 16px; font-weight: 700">{badge}</span>' if badge else ''
    parts = ['<section aria-label="Образ на сегодня" style="margin-top: 16px; padding: 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 24px; display: flex; flex-direction: column">']
    if prisms: parts.append(chips_prisms(prisms))
    parts.append(collage(items, chip))
    parts.append(f'<div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 10px"><b style="font-size: 16px; line-height: 21px">{title}</b>{head_r}</div>')
    parts.append(f'<span style="font-size: 14px; line-height: 20px; color: #6b5e64">{comp}</span>')
    if why:
        lab, txt = why
        parts.append(f'<div style="margin-top: 10px; padding: 10px 12px; background: #f4ebef; border-radius: 14px"><span style="display: block; font-size: 12px; line-height: 16px; font-weight: 600; color: #9b3a57">{lab}</span><span style="display: block; font-size: 14px; line-height: 20px">{txt}</span></div>')
    if buttons:
        (p_t, p_h), (s_t, s_h) = buttons
        parts.append(f'<div style="display: grid; grid-template-columns: minmax(0, 1fr) 112px; gap: 10px; margin-top: 12px">{btn_primary(p_t, p_h)}{btn_secondary(s_t, s_h)}</div>')
    parts.append('</section>')
    return '\n'.join(parts)

OWN4 = [(CO, 'Пальто', False), (SW, 'Свитер', False), (JE, 'Джинсы', False), (BG, 'Сумка', False)]
MARK3 = [(SW, 'Свитер', False), (JE, 'Джинсы', False), (CO, 'Пальто', False)]
MIX3 = [(SN, 'Кеды, твоя вещь', True), (CO, 'Пальто', False), (JE, 'Джинсы', False)]
WHY_FULL = ('Почему так · Мой стиль', 'Дождь и +6: пальто сверху, свитер под него, белые кроссовки оставь дома.')
BTN_FULL = (('Надела', 'TodayWorn.dc.html'), ('Другой', 'TodayOutOfLooks.dc.html'))
ROW_SHOES = row('FeedQuery.dc.html', dashed(), 'Не хватает закрытой обуви', 'Под этот образ, в магазинах Казани')
ROW_RALIA = row('Stylist.dc.html', AVATAR, 'Спросить стилиста про образ', 'ИИ-стилист, ответит сразу')

def own_card(subt):
    return (f'<a href="AddSheet.dc.html" style="display: flex; flex-direction: column; gap: 6px; margin-top: 16px; padding: 18px; background: #9b3a57; color: #f4efe4; border-radius: 24px; text-decoration: none; {SHADOW}">'
            f'<b style="{UNB}; font-size: 22px; line-height: 26px">Сфотографируй одну свою вещь</b>'
            f'<span style="font-size: 14px; line-height: 20px; color: #f4efe4">{subt}</span>'
            f'<span style="margin-top: 8px; align-self: flex-start; display: flex; align-items: center; gap: 8px; height: 48px; padding: 0 18px; border-radius: 13px; background: #fdf7f9; color: #272128; font-size: 16px; font-weight: 600">{ic("cam", 18, "#272128")}Сфотографировать</span></a>')
nophoto_card = (f'<a href="Photo.dc.html" style="display: flex; flex-direction: column; gap: 10px; margin-top: 16px; padding: 18px; background: #9b3a57; color: #f4efe4; border-radius: 24px; text-decoration: none; {SHADOW}">'
                f'<b style="{UNB}; font-size: 22px; line-height: 26px">Образ уже собран. Не хватает тебя</b>'
                '<span style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px">' + ''.join(f'<img src="{s}" alt="" style="width: 100%; height: 112px; border-radius: 12px; object-fit: cover">' for s in (SW, JE, CO)) + '</span>'
                '<span style="font-size: 14px; line-height: 20px; color: #f4efe4">Одно фото в полный рост, и примерю на тебе.</span>'
                f'<span style="align-self: flex-start; display: flex; align-items: center; gap: 8px; height: 48px; padding: 0 18px; border-radius: 13px; background: #fdf7f9; color: #272128; font-size: 16px; font-weight: 600">{ic("cam", 18, "#272128")}Сфотографироваться</span></a>')
feed_row = lambda s: row('Feed.dc.html', thumbs([DR, SN]), 'Лента под тебя уже готова', s)

screens = {}
# день 1
screens['TodayNew.dc.html'] = ('Сегодня: после «Нравится»', [header(D1), own_card('Соберу с ней 3 образа, как первый.'),
    row('WardrobeFirst.dc.html', thumbs([TRY], pos='50% 20%'), 'Твой первый образ', 'В шкафу, в образах'), feed_row('Собрана по твоим 10 отметкам')])
screens['TodayMeh.dc.html'] = ('Сегодня: после «Не очень»', [header(D1), own_card('Соберу с ней образ и примерю на тебе.'),
    row('RevealMeh.dc.html', thumbs([DR, CO, SN]), 'Другое сочетание', 'Примерю то, что ещё не пробовали'), feed_row('Учла, что первый образ не зашёл')])
screens['TodaySorry.dc.html'] = ('Сегодня: после «Прости»', [header(D1), own_card('Соберу с ней образ и примерю на тебе.'),
    row('Prisms.dc.html', thumbs([MOOD]), 'Твой мудборд', 'Подскажи, что тебе близко'), feed_row('Собрана по твоим 10 отметкам')])
screens['TodayNoPhoto.dc.html'] = ('Сегодня: без фото', [header(D1), nophoto_card,
    row('AddSheet.dc.html', dashed(), 'Одна своя вещь', 'Соберу образ с тем, что ты уже носишь'), feed_row('Собрана по твоим 10 отметкам')])
# утро 2-го дня, своих вещей нет
screens['TodayDay2.dc.html'] = ('Сегодня: утро 2-го дня', [header(D2),
    plate(MARK3, 'Из отмеченного, не из шкафа', 'Образ на сегодня', 'Свитер, джинсы, пальто',
          ('Почему так', 'Дождь и +8: пальто сверху. Собрано из того, что ты отметила.'),
          (('Снять свою вещь', 'AddSheet.dc.html'), ('Другой', 'TodayOutOfLooks.dc.html')), badge='Новое'),
    row('WardrobeFirst.dc.html', thumbs([TRY], pos='50% 20%'), 'Твой первый образ', 'В шкафу, в образах')])
# первая своя вещь
first_banner = (f'<div role="status" style="display: flex; align-items: center; gap: 12px; margin-top: 16px; min-height: 56px; box-sizing: border-box; padding: 8px 12px; background: #ece0e5; border-radius: 16px">'
                f'{thumbs([SN])}<span style="font-size: 14px; line-height: 20px; font-weight: 600">Вещь в шкафу. Вот образ с ней</span></div>')
screens['TodayFirstItem.dc.html'] = ('Сегодня: первая своя вещь', [header(D2), first_banner,
    plate(MIX3, '1 из шкафа · 2 из отмеченного', 'Образ на сегодня', 'Кеды, пальто, джинсы', None,
          (('Сохранить образ', 'Wardrobe.dc.html'), ('Другой', 'TodayOutOfLooks.dc.html'))).replace('margin-top: 16px; padding: 14px;', 'margin-top: 12px; padding: 14px;', 1),
    row('AddSheet.dc.html', dashed(), 'Ещё одна своя вещь', 'И образ будет весь твой')])
# шкаф наполнен
full_plate = plate(OWN4, '4 вещи из шкафа', 'Образ на сегодня', 'Пальто, свитер, прямые джинсы, сумка', WHY_FULL, BTN_FULL, prisms='Мой стиль')
screens['Today.dc.html'] = ('Сегодня: шкаф наполнен', [header(DW), full_plate, ROW_SHOES, ROW_RALIA])
# после «Надела»
worn = ('<section aria-label="Сегодня в этом" style="display: flex; align-items: center; gap: 14px; margin-top: 16px; min-height: 96px; box-sizing: border-box; padding: 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 24px">'
        + thumbs([CO, SW, JE, BG], 40, 48) +
        '<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px"><b style="font-size: 16px; line-height: 21px">Сегодня в этом</b><span style="font-size: 14px; line-height: 20px; color: #6b5e64">Завтра подберу другой</span></span></section>')
toast = ('<div role="status" style="position: absolute; left: 16px; right: 16px; bottom: 96px; display: flex; align-items: center; justify-content: space-between; min-height: 52px; box-sizing: border-box; padding: 4px 8px 4px 16px; background: #272128; color: #fdf7f9; border-radius: 14px">'
         '<span style="font-size: 14px; line-height: 20px; font-weight: 600">Записано</span>'
         '<a href="Today.dc.html" style="display: flex; align-items: center; min-height: 44px; padding: 0 10px; color: #fdf7f9; font-size: 14px; font-weight: 600">Отменить</a></div>')
screens['TodayWorn.dc.html'] = ('Сегодня: после «Надела»', [header(DW), worn, ROW_SHOES, ROW_RALIA, toast])
# сочетания кончились (своих 1–4)
def chip(t): return f'<button type="button" aria-pressed="false" style="height: 44px; padding: 0 14px; border: 0; border-radius: 999px; background: #fdf7f9; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; font: inherit; font-size: 14px; font-weight: 600">{t}</button>'
out_plate = ('<section aria-label="Образ на сегодня" style="margin-top: 16px; padding: 16px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 24px; display: flex; flex-direction: column">'
             f'<div style="display: flex; align-items: center; justify-content: space-between; gap: 12px">{thumbs([SN, BG], 40, 48)}<span style="font-size: 12px; line-height: 16px; font-weight: 600; color: #6b5e64">Вариант 3 из 3</span></div>'
             '<b style="margin-top: 12px; font-size: 16px; line-height: 21px">Больше сочетаний нет</b>'
             '<span style="margin-top: 2px; font-size: 14px; line-height: 20px; color: #6b5e64">Из этих вещей новое не собрать. Добавь ещё одну, и соберу другие.</span>'
             '<span style="margin-top: 14px; font-size: 13px; line-height: 18px; font-weight: 600; color: #6b5e64">Что не так?</span>'
             '<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px">' + chip('Не по погоде') + chip('Не мой цвет') + chip('Не то настроение') + '</div>'
             f'<div style="margin-top: 14px">{btn_primary("Снять ещё вещь", "AddSheet.dc.html")}</div></section>')
screens['TodayOutOfLooks.dc.html'] = ('Сегодня: сочетания кончились', [header(D2), out_plate,
    row('FeedQuery.dc.html', dashed(), 'Не хватает: закрытые ботинки', 'В магазинах Казани')])
# загрузка
sk = lambda w, h, mt=0, r=8: f'<span style="display: block; width: {w}; height: {h}px; margin-top: {mt}px; border-radius: {r}px; background: #ece0e5"></span>'
load_plate = ('<section aria-label="Образ на сегодня" aria-busy="true" style="margin-top: 16px; padding: 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 24px; display: flex; flex-direction: column">'
              '<span style="display: flex; align-items: center; gap: 8px; margin-bottom: 10px; font-size: 13px; line-height: 18px; font-weight: 600; color: #6b5e64"><span class="ob-pulse" aria-hidden="true" style="width: 8px; height: 8px; border-radius: 4px; background: #a8425f"></span>Подбираю сочетание</span>'
              + sk('100%', 188, 0, 18) + sk('46%', 16, 12) + sk('70%', 14, 8) +
              '<div style="display: grid; grid-template-columns: minmax(0, 1fr) 112px; gap: 10px; margin-top: 14px">' + sk('100%', 56, 0, 13) + sk('100%', 56, 0, 13) + '</div></section>')
sk_row = '<div style="margin-top: 10px; height: 64px; border-radius: 16px; background: #fdf7f9; border: 1px solid #e6d6dc"></div>'
screens['TodayLoading.dc.html'] = ('Сегодня: загрузка', [header(D2), load_plate, sk_row])
# нет связи
off_plate = ('<section aria-label="Образ на сегодня" style="margin-top: 16px; min-height: 300px; box-sizing: border-box; padding: 20px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 24px; display: flex; flex-direction: column; justify-content: center">'
             '<b style="font-size: 16px; line-height: 21px">Нет связи</b>'
             '<span style="margin-top: 4px; font-size: 14px; line-height: 20px; color: #6b5e64">Соберу образ, как только появится сеть.</span>'
             f'<div style="margin-top: 16px">{btn_secondary("Повторить", "TodayDay2.dc.html", 48)}</div></section>')
screens['TodayOffline.dc.html'] = ('Сегодня: нет связи', [header('Среда, 15 октября'), off_plate,
    row('WardrobeFirst.dc.html', thumbs([TRY], pos='50% 20%'), 'Вчерашний образ', 'Можно посмотреть без сети')])
# нет города
nocity_sub = 'Вторник, 21 октября · <a href="CityPick.dc.html" style="font-weight: 600; color: #a8425f; text-decoration: none">Указать город</a>'
screens['TodayNoCity.dc.html'] = ('Сегодня: нет города', [header(nocity_sub),
    plate(OWN4, '4 вещи из шкафа', 'Образ на сегодня', 'Пальто, свитер, прямые джинсы, сумка',
          ('Почему так · Мой стиль', 'Пальто сверху, свитер под него. С погодой подберу точнее.'), BTN_FULL, prisms='Мой стиль'),
    row('FeedQuery.dc.html', dashed(), 'Не хватает закрытой обуви', 'Под этот образ, в магазинах'), ROW_RALIA])
# событие
close = f'<button type="button" aria-label="Скрыть анонс" style="flex: none; width: 44px; height: 44px; margin: -6px -6px -6px 0; border: 0; border-radius: 12px; background: transparent; display: flex; align-items: center; justify-content: center">{ic("x", 18, "#6b5e64", 2)}</button>'
event_row = ('<div style="display: flex; align-items: center; gap: 4px; margin-top: 10px; min-height: 64px; box-sizing: border-box; padding: 0 6px 0 0; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px">'
             f'<a href="Today.dc.html" style="flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; min-height: 62px; padding: 10px 0 10px 12px; box-sizing: border-box; text-decoration: none; color: #272128">{CALTILE}'
             '<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">Субботний своп в Казани</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Кремлёвская, 21 · сб, 14:00</span></span></a>'
             + close.replace('margin: -6px -6px -6px 0; ', '') + '</div>')
screens['TodayEvent.dc.html'] = ('Сегодня: анонс события', [header(DW), full_plate, ROW_SHOES, event_row])

for f, (title, parts) in screens.items():
    open(P + f, 'w').write(page(title, '\n\n'.join(parts) + '\n\n' + nav(f)))

# шторка «+ Вещь»
def sheet_row(icon, title, right='', strong=False):
    w = 700 if strong else 600
    return (f'<a href="Wardrobe.dc.html" style="display: flex; align-items: center; gap: 14px; min-height: 60px; border-bottom: 1px solid #e6d6dc; text-decoration: none; color: #272128">'
            f'<span style="flex: none; width: 40px; height: 40px; border-radius: 12px; background: {"#232323" if strong else "#ece0e5"}; display: flex; align-items: center; justify-content: center">{ic(icon, 20, "#ffffff" if strong else "#272128")}</span>'
            f'<span style="flex: 1; font-size: 16px; line-height: 21px; font-weight: {w}">{title}</span>{right}</a>')
add = '\n'.join([
    '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="Today" hint-size="390px,844px"></dc-import></div>',
    '<a href="Today.dc.html" aria-label="Закрыть" style="position: absolute; inset: 0; background: rgba(39,33,40,.42)"></a>',
    '<section role="dialog" aria-label="Добавить вещь" style="position: absolute; left: 0; right: 0; bottom: 0; box-sizing: border-box; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">',
    '<span style="align-self: center; width: 36px; height: 4px; border-radius: 2px; background: #d9c6ce"></span>',
    '<h2 style="margin: 18px 0 0; font-size: 22px; line-height: 28px; font-weight: 700">Добавить вещь</h2>',
    '<p style="margin: 4px 0 8px; font-size: 14px; line-height: 20px; color: #6b5e64">Уберу фон и подпишу вещь, поправить можно потом.</p>',
    sheet_row('cam', 'Снять', strong=True), sheet_row('img', 'Из галереи'),
    sheet_row('heart', 'Из сохранённого', '<span style="font-size: 14px; line-height: 20px; font-weight: 600; color: #6b5e64">12</span>'),
    '</section>'])
open(P + 'AddSheet.dc.html', 'w').write(page('Добавить вещь', add, root="position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"))

# подписанный «+» и кегль 12 в остальных навбарах
for f in ['Prisms.dc.html', 'Stylist.dc.html', 'Wardrobe.dc.html', 'WardrobeFirst.dc.html']:  # Feed — build_feed.py, каталога нет
    s = open(P + f).read()
    a = s.index('<nav aria-label="Разделы"'); b = s.index('</nav>', a)
    navs = s[a:b]
    new, n = re.subn(r'<button type="button" aria-label="Добавить вещь в шкаф".*?</button>', PLUS_DARK if f == 'Feed.dc.html' else PLUS_LIGHT, navs, flags=re.S)
    if n == 0 and 'AddSheet.dc.html' in navs:
        continue
    assert n == 1, f
    new = new.replace('font-size: 11px; line-height: 14px', 'font-size: 12px; line-height: 14px')
    s = s[:a] + new + s[b:]
    open(P + f, 'w').write(s)
print('built', len(screens) + 1)
