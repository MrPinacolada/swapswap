# ИИ-стилист 2.0 (README §23): переписка с одним стилистом «Нить», каркас под живых стилистов в следующем MVP.
# Детали — из нынешнего чата сделки (шапка, ChatBubble, композер), плитки образов и строка «не хватает» — из Шкафа.
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_shkaf.py')).read()
g = {'__name__': 'sk', 'sys': sys, '__file__': os.path.join(here, 'build_shkaf.py')}
exec(compile(src[:src.index('# 11 · наполненный шкаф')], 'sk', 'exec'), g)
P, page, ic, UNB, K, NAMES = g['P'], g['page'], g['ic'], g['UNB'], g['K'], g['NAMES']
flat_frame, mini, IMG, FL = g['flat_frame'], g['mini'], g['IMG'], g['FLAT_LAYOUTS']
FL['coatjeans'] = [('coat', .02, .06, .52, -3, 1), ('jeans', .40, .30, .50, 2.5, 2), ('sneakers', .54, .72, .38, -10, 4)]
FL['coatbag'] = [('coat', .04, .06, .56, -3, 1), ('dress', .40, .10, .46, 2, 2), ('bag', .52, .66, .38, 10, 4)]

NAME, LETTER = 'Нить', 'Н'   # владелец 15.10: «имя просто Нить»
SEES = 'Вижу твой Шкаф, сохранённое в магазинах и мерки из профиля.'
ROOT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 0 0; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
BACK = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #272128; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg>'
IMGI = '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #6b5e64; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round"><rect x="3.5" y="4.5" width="17" height="15" rx="3"/><circle cx="9" cy="9.5" r="1.8"/><path d="M4 17l5-4.5 3.5 3 3-2.5L20 17"/></svg>'
HEART = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #272128; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"/></svg>'
HEART_ON = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: #a8425f"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"/></svg>'
CHEV = ic('chev', 18, '#6b5e64', 2)
X = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #6b5e64; stroke-width: 2; stroke-linecap: round"><path d="M6 6l12 12M18 6L6 18"/></svg>'

def avatar(size=40):
    # владелец 15.10: аватарка вместо буквы — игла с ниткой (не лицо и не искры: у живых стилистов будет фото)
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 40 40" aria-hidden="true" style="flex: none; display: block">'
            '<circle cx="20" cy="20" r="20" fill="#9b3a57"/>'
            '<path d="M10.5 30.5 L26.5 12.5" stroke="#fdf7f9" stroke-width="2.1" stroke-linecap="round"/>'
            '<ellipse cx="25.6" cy="13.6" rx="1.05" ry="2.3" transform="rotate(41.6 25.6 13.6)" fill="#9b3a57" stroke="#fdf7f9" stroke-width="1.2"/>'
            '<path d="M25.6 13.6 C 31 9.5, 35.5 15.5, 31 19 C 26.5 22.5, 22 28, 26.5 30.5 C 30.5 32.5, 33.5 28, 30.5 26" fill="none" stroke="#f3dde4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')

def header(back='Prisms.dc.html'):
    return ('<div style="flex: none; display: flex; align-items: center; gap: 4px; height: 56px; padding: 0 16px 0 4px; border-bottom: 1px solid #e6d6dc">'
            f'<a href="{back}" aria-label="Назад" style="flex: none; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center">{BACK}</a>'
            f'<a href="StylistAbout.dc.html" aria-label="{NAME}: про стилиста" style="flex: 1; display: flex; align-items: center; gap: 10px; min-height: 44px; text-decoration: none; color: #272128">'
            f'{avatar(40)}<b style="font-size: 16px; line-height: 20px; font-weight: 600">{NAME}</b></a></div>')

def ctx_bar(thumb_html, text, href):
    # itemBar чата сделки: о чём разговор, «×» убирает
    return ('<div style="flex: none; display: flex; align-items: center; gap: 10px; padding: 0 4px 0 16px; min-height: 44px; background: #ece0e5">'
            f'{thumb_html}<span style="flex: 1; font-size: 13px; line-height: 17px; font-weight: 500; color: #4a4046">{text}</span>'
            f'<a href="{href}" aria-label="Убрать" style="width: 44px; height: 44px; display: flex; align-items: center; justify-content: center">{X}</a></div>')

def thread(parts, center=False):
    # лента сообщений, прижата к низу (как перевёрнутый FlatList); лишнее уходит под шапку.
    # Пустая переписка (только знакомство) — знакомство по центру.
    jc = 'center' if center else 'flex-end'
    return (f'<div style="flex: 1; min-height: 0; overflow: hidden; display: flex; flex-direction: column; justify-content: {jc}; padding: 12px 16px 4px">'
            '<div style="flex: none; display: flex; flex-direction: column">' + ''.join(parts) + '</div></div>')

def meta(t, right=True):
    return f'<span style="display: block; margin-top: 2px; text-align: {"right" if right else "left"}; font-size: 11px; line-height: 14px; color: #6b5e64">{t}</span>'
def theirs(text, t='', mt=12):
    return (f'<div style="align-self: flex-start; max-width: 82%; margin-top: {mt}px; box-sizing: border-box; padding: 9px 13px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 20px 20px 20px 6px; font-size: 15px; line-height: 21px">'
            f'{text}{meta(t) if t else ""}</div>')
def mine(text, t='', mt=12, note=None):
    m = meta(note or t)
    return (f'<div style="align-self: flex-end; max-width: 82%; margin-top: {mt}px; box-sizing: border-box; padding: 9px 13px; background: #f3dde4; border-radius: 20px 20px 6px 20px; font-size: 15px; line-height: 21px">'
            f'{text}{m}</div>')
def mine_photo(src, caption, t, fit='cover'):
    return ('<div style="align-self: flex-end; width: 200px; margin-top: 12px; border-radius: 20px 20px 6px 20px; overflow: hidden; background: #f3dde4">'
            f'<img src="{src}" alt="Её фото вещи" style="display: block; width: 200px; height: 236px; object-fit: {fit}; object-position: 50% 20%; background: #ece0e5">'
            f'<div style="padding: 8px 13px 9px; font-size: 15px; line-height: 21px">{caption}{meta(t)}</div></div>')

def look(layout, shop=False, saved=False, meh=False, caption=''):
    # владелец 15.10: под каждым образом «Не очень» и ♥, как на «Сегодня»; ♥ кладёт образ в Шкаф
    h = HEART_ON if saved else HEART
    tile = flat_frame(156, 208, layout, caption=caption, shop=shop)
    if meh:
        tile = f'<div style="opacity: .45">{tile}</div>'
    mst = 'background: #272128; color: #fdf7f9; border: 1px solid #272128' if meh else 'background: #fdf7f9; color: #272128; border: 1px solid #e6d6dc'
    hst = 'background: #f3dde4; border: 1px solid #f3dde4' if saved else 'background: #fdf7f9; border: 1px solid #e6d6dc'
    return ('<div style="flex: none; width: 156px; display: flex; flex-direction: column; gap: 8px">' + tile
            + '<div style="display: flex; gap: 8px">'
            f'<button type="button" aria-pressed="{"true" if meh else "false"}" style="flex: 1; height: 44px; padding: 0; border-radius: 13px; {mst}; font: inherit; font-size: 14px; font-weight: 600">Не очень</button>'
            f'<button type="button" aria-pressed="{"true" if saved else "false"}" aria-label="{"В Шкафу" if saved else "Нравится: образ в Шкаф"}" style="flex: none; width: 52px; height: 44px; padding: 0; border-radius: 13px; {hst}; display: flex; align-items: center; justify-content: center">{h}</button></div></div>')
def looks(*tiles):
    return '<div style="display: flex; gap: 10px; margin: 8px -16px 0 0; overflow: hidden">' + ''.join(tiles) + '</div>'
def skel():
    return '<span class="ob-pulse" style="flex: none; width: 156px; height: 208px; border-radius: 20px; background: #ece0e5"></span>'
WANT = lambda key: f'<span style="flex: none; display: flex; align-items: center; justify-content: center; width: 32px; height: 40px; padding: 3px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 6px; background: #fdf7f9"><img src="{K[key]}" alt="" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
def need(own, want, title, href='FeedQuery.dc.html'):
    # строка «не хватает» из Шкафа: своя вещь в обводке, недостающая в пунктире, без цены и бренда (цена только в 11п, erid в 13и)
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; margin-top: 8px; min-height: 64px; box-sizing: border-box; padding: 10px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">'
            f'<span style="flex: none; display: flex; gap: 4px">{mini(own, True, 32, 40)}{WANT(want)}</span>'
            f'<span style="flex: 1; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">{title}</b>'
            '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Есть в магазинах-партнёрах</span></span>' + CHEV + '</a>')
def action(title, sub, href, lead):
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; margin-top: 8px; min-height: 64px; box-sizing: border-box; padding: 10px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">'
            f'<span style="flex: none; width: 40px; height: 40px; border-radius: 12px; background: #ece0e5; display: flex; align-items: center; justify-content: center">{lead}</span>'
            f'<span style="flex: 1; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">{title}</b>'
            f'<span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span>' + CHEV + '</a>')

def chips(items, dim=False):
    # быстрые вопросы: рамка WardrobeFilterChips, тап сразу отправляет; при наборе текста ряд прячется
    op = 'opacity: .45;' if dim else ''
    out = ''.join(f'<button type="button" style="flex: none; height: 40px; padding: 0 14px; border: 1px solid #e6d6dc; border-radius: 13px; background: #fdf7f9; color: #272128; font: inherit; font-size: 14px; font-weight: 600; white-space: nowrap">{t}</button>' for t in items)
    return f'<div role="group" aria-label="Быстрые вопросы" style="flex: none; display: flex; gap: 8px; padding: 8px 0 0 16px; overflow: hidden; {op}">{out}</div>'

def composer(text='', placeholder=f'Спросить {NAME}', send_on=False):
    # композер чата сделки: скрепка 44, поле от 42 (радиус 20), отправка — графитовый круг 44
    shown = text or placeholder
    col = '#272128' if text else '#6b5e64'
    return ('<div style="flex: none; display: flex; align-items: flex-end; gap: 8px; padding: 8px 16px 34px">'
            f'<a href="StylistAttach.dc.html" aria-label="Фото вещи" style="flex: none; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center">{IMGI}</a>'
            f'<div style="flex: 1; min-height: 42px; box-sizing: border-box; padding: 10px 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 20px; font-size: 15px; line-height: 20px; color: {col}">{shown}</div>'
            f'<span aria-label="Отправить" style="flex: none; width: 44px; height: 44px; border-radius: 22px; background: #232323; opacity: {1 if send_on else .35}; display: flex; align-items: center; justify-content: center; color: #ffffff; font-size: 20px; line-height: 22px; font-weight: 700">↑</span></div>')

INTRO = ('<div style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 0 12px 6px">'
         + avatar(64) + f'<b style="margin-top: 10px; font-size: 20px; line-height: 26px">{NAME}</b>'
         f'<p style="margin: 8px 0 0; font-size: 15px; line-height: 21px; color: #4a4046; text-wrap: pretty">ИИ-стилист. {SEES} Подскажу, что надеть, с чем носить и чего не хватает.</p>'
         '<p style="margin: 8px 0 0; font-size: 13px; line-height: 18px; color: #6b5e64">Про фигуру, питание и здоровье не советую.</p></div>')

_NEW = []
def save(name, title, parts, extra=''):
    open(P + name + '.dc.html', 'w').write(page(title, '\n'.join(parts) + extra, root=ROOT)); _NEW.append(name)

Q1 = mine('Что надеть завтра на выставку?', '18:40')
def a1(meh=False, saved=False):
    return (theirs('Завтра +8 и сухо. Два варианта из твоего: платье с пальто, если хочется наряднее, или свитер с джинсами, если весь день на ногах.', '18:40')
            + looks(look('party', saved=saved), look('casual', meh=meh), look('bag')) + need('coat', 'bag', 'К пальто не хватает сумки'))
A1 = a1()

# 12 · первый заход: знакомство и быстрые вопросы (решение владельца 15.10: без подборок на входе)
save('Stylist', NAME, [header(), thread([INTRO], center=True),
     chips(['Что надеть завтра', 'С чем носить пальто', 'Чего не хватает в Шкафу', 'Образ на выходные']), composer()])
# 12а · думает: настоящий статус сервера, скелетоны плиток
save('StylistThinking', f'{NAME}: думает', [header(), thread([INTRO, Q1,
     theirs('<span class="ob-pulse" style="color: #6b5e64">Смотрю Шкаф</span>', ''), looks(skel(), skel(), skel())]),
     composer(text='')])
# 12б · ответ: «почему так», образы плитками полки, строка «не хватает»
save('StylistAnswer', f'{NAME}: ответ', [header(), thread([INTRO, Q1, A1]),
     chips(['Ещё варианты', 'Попроще', 'Что накинуть сверху']), composer()])
# 12б′ · «Не очень» на образе: образ гаснет, Нить спрашивает, что не так (причины как на «Сегодня», 9г); повторный тап снимает
save('StylistMeh', f'{NAME}: «Не очень» на образе', [header(), thread([Q1, a1(meh=True),
     theirs('Учту. Что не так с этим образом?', '18:41')]),
     chips(['Не мой стиль', 'Не по погоде', 'Слишком смело', 'Другой вариант']), composer()])
# 12о · через неделю: переписка хранится и уходит с каждым новым вопросом, Нить помнит прошлое (владелец 15.10)
def day(t):
    return f'<span style="align-self: center; margin-top: 14px; padding: 3px 10px; border-radius: 999px; background: #ece0e5; font-size: 12px; line-height: 16px; font-weight: 600; color: #6b5e64">{t}</span>'
save('StylistWeek', f'{NAME}: через неделю', [header(), thread([day('8 октября'), theirs('Для выставки: платье с пальто или свитер с джинсами.', '18:40'), day('Сегодня'),
     mine('Что надеть на день рождения?', '11:20'),
     theirs('Помню платье с пальто к выставке. На день рождения можно смелее: то же платье, но с сумкой.', '11:20'),
     looks(look('coatbag'), look('party'))]),
     chips(['Ещё варианты', 'Без пальто', 'Попроще']), composer()])
# 12в · вопрос с фото своей вещи
save('StylistPhoto', f'{NAME}: вопрос с фото', [header(), thread([
     mine_photo(IMG('sm-vest'), 'С чем носить?', '12:05'),
     theirs('Жилет хорошо ложится поверх тонкого свитера или рубашки. Из твоего: со свитером, прямыми джинсами и кроссовками.', '12:05'),
     looks(look('casual'), look('coatjeans'))]),
     chips(['Добавить жилет в Шкаф', 'Ещё варианты', 'Наряднее']), composer()])
# 12в′ · скрепка: шторка источника фото (ChatPhotoSourceSheet с другим текстом)
def srow(icon, t, first=False):
    return (f'<a href="StylistPhoto.dc.html" style="display: flex; align-items: center; gap: 14px; min-height: 56px; {"" if first else "border-top: 1px solid #e6d6dc;"} text-decoration: none; color: #272128">'
            f'{icon}<span style="flex: 1; font-size: 16px; line-height: 21px">{t}</span></a>')
HANG = ic('hanger', 22, '#272128')
attach = ('<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.45)"></div>'
          '<section role="dialog" aria-label="Покажи вещь или образ" style="position: absolute; left: 0; right: 0; bottom: 0; z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
          '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
          '<b style="font-size: 20px; line-height: 26px">Покажи вещь или образ</b>'
          '<span style="margin: 4px 0 8px; font-size: 14px; line-height: 20px; color: #6b5e64">Отвечу про вещь и сочетания, не про фигуру</span>'
          + srow(ic('cam', 22, '#272128'), 'Снять', True) + srow(IMGI.replace('#6b5e64', '#272128'), 'Из галереи') + srow(HANG, 'Из Шкафа') + '</section>')
save('StylistAttach', f'{NAME}: фото в вопрос', [header(), thread([INTRO], center=True),
     chips(['Что надеть завтра', 'С чем носить пальто', 'Чего не хватает в Шкафу']), composer()], extra=attach)

# решение владельца 15.10: свои вещи в приоритете → нет своих: из сохранённого в магазинах → нет ничего: просит хоть что-то и сам предлагает пути
Q2 = mine('Что надеть на выходные?', '10:12')
add_tile = ('<a href="AddSheet.dc.html" style="flex: none; width: 156px; height: 208px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 20px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 12px; text-align: center; text-decoration: none; color: #272128">'
            f'<span style="width: 44px; height: 44px; border-radius: 22px; background: #232323; display: flex; align-items: center; justify-content: center">{ic("cam", 20, "#ffffff")}</span>'
            '<span style="font-size: 15px; line-height: 20px; font-weight: 700">Снять свою вещь</span></a>')
save('StylistSaved', f'{NAME}: собираю из сохранённого', [header(), thread([INTRO, Q2,
     theirs('Своих вещей в Шкафу пока нет, поэтому собираю из того, что ты сохранила в магазинах. Сними хотя бы одну свою, и образы станут твоими.', '10:12'),
     looks(look('party', shop=True), look('casual', shop=True), add_tile)]),
     chips(['Ещё варианты', 'Что взять в базу', 'Попроще']), composer()])
Q3 = mine('Что надеть завтра?', '09:30')
MOOD = ic('prism', 22, '#9b3a57')
save('StylistNothing', f'{NAME}: пока не из чего собрать', [header(), thread([INTRO, Q3,
     theirs('Пока не из чего собрать: в Шкафу нет ни твоих вещей, ни сохранённого в магазинах. Нужно хоть что-то одно. Вот с чего можно начать:', '09:30'),
     action('Собрать мудборд', 'Пара минут, и пойму, что тебе близко', 'Prisms.dc.html', MOOD),
     action('Снять свою вещь', 'Одной уже хватит для первого образа', 'AddSheet.dc.html', ic('cam', 22, '#9b3a57')),
     action('Полистать магазины', 'Сохрани то, что понравится, и соберу из этого', 'Feed.dc.html', ic('bag', 22, '#9b3a57'))]),
     chips(['Подбери базу из магазинов', 'Что надеть в офис']), composer()])

# входы: «Сегодня» (9б↓), карточка своей вещи «С чем носить»
TODAY_THUMB = '<span style="flex: none; display: flex; gap: 3px">' + ''.join(f'<span style="width: 26px; height: 26px; border-radius: 12px; background: #fdf7f9; display: flex; align-items: center; justify-content: center; overflow: hidden"><img src="{K[k]}" alt="" style="max-width: 22px; max-height: 22px; object-fit: contain"></span>' for k in ('coat', 'sweater', 'sneakers')) + '</span>'
save('StylistFromToday', f'{NAME}: про образ на сегодня', [header('TodayScroll.dc.html'), ctx_bar(TODAY_THUMB, 'Про образ на сегодня', 'Stylist.dc.html'), thread([INTRO], center=True),
     chips(['Чем заменить кроссовки', 'Что накинуть сверху', 'Наряднее']), composer(placeholder='Спросить про этот образ')])
COAT_THUMB = f'<span style="flex: none; width: 26px; height: 26px; border-radius: 12px; background: #fdf7f9; display: flex; align-items: center; justify-content: center"><img src="{K["coat"]}" alt="" style="max-width: 22px; max-height: 22px; object-fit: contain"></span>'
save('StylistFromItem', f'{NAME}: с чем носить вещь', [header('StylistEntryItem.dc.html'), ctx_bar(COAT_THUMB, 'Пальто с поясом', 'Stylist.dc.html'), thread([
     mine('С чем носить пальто с поясом?', '19:02'),
     theirs('Пальто светлое и ровное, с ним хорошо работают тёмный низ и простая обувь. Из твоего:', '19:02'),
     looks(look('coatjeans'), look('coatbag'), look('party')), need('coat', 'bag', 'К пальто не хватает сумки')]),
     chips(['Ещё варианты', 'Наряднее', 'На каждый день']), composer()])
# вход из карточки своей вещи (11д) — строка «Спросить Нить» под «С чем носить»
ic_src = open(P + 'ItemCard.dc.html').read()
ask = (f'<a href="StylistFromItem.dc.html" style="display: flex; align-items: center; gap: 12px; margin-top: 12px; min-height: 52px; text-decoration: none; color: #272128">{avatar(32)}'
       f'<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px">Спросить {NAME}, с чем носить</b>'
       '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Соберу образы с этой вещью</span></span>' + CHEV + '</a>')
anchor = '<a href="FeedQuery.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: 14px; min-height: 52px; border-top: 1px solid #e6d6dc;'
assert ic_src.count(anchor) == 1
entry = ic_src.replace(anchor, ask + anchor).replace('<title>Шкаф: карточка вещи</title>', f'<title>{NAME}: вход из карточки вещи</title>')
open(P + 'StylistEntryItem.dc.html', 'w').write(entry); _NEW.append('StylistEntryItem')

# 12м · шторка «Про Нить» (тап по шапке). В следующем MVP эта же шторка — выбор стилиста
def arow(t, sub, href, first=False, tone='#272128'):
    s = f'<span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span>' if sub else ''
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; min-height: 52px; {"" if first else "border-top: 1px solid #e6d6dc;"} text-decoration: none; color: {tone}">'
            f'<span style="flex: 1; display: flex; flex-direction: column"><span style="font-size: 16px; line-height: 21px">{t}</span>{s}</span>{CHEV if href.endswith("Docs.dc.html") else ""}</a>')
about = ('<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.45)"></div>'
         '<section role="dialog" aria-label="Про стилиста" style="position: absolute; left: 0; right: 0; bottom: 0; z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
         '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 16px; border-radius: 2px; background: #d8c9cf"></span>'
         f'<div style="display: flex; align-items: center; gap: 14px">{avatar(64)}<span style="display: flex; flex-direction: column"><b style="font-size: 20px; line-height: 26px">{NAME}</b>'
         '<span style="font-size: 14px; line-height: 20px; color: #6b5e64">ИИ-стилист · отвечает сразу</span><span style="font-size: 14px; line-height: 20px; color: #6b5e64">Ответы формирует ИИ</span></span></div>'
         '<b style="margin-top: 18px; font-size: 15px; line-height: 20px">Что вижу</b>'
         '<p style="margin: 4px 0 0; font-size: 15px; line-height: 21px">Твой Шкаф, сохранённое в магазинах, мерки из профиля и нашу переписку: помню, о чём говорили. Фото в полный рост не вижу.</p>'
         '<b style="margin-top: 14px; font-size: 15px; line-height: 20px">Чего не делаю</b>'
         '<p style="margin: 4px 0 0; font-size: 15px; line-height: 21px">Не оцениваю фигуру и не советую про питание и здоровье. Вещи из магазинов показываю только как недостающие к твоим.</p>'
         '<div style="margin-top: 14px">' + arow('Как работают подборки', '', 'ProfileDocs.dc.html', True) + arow('Очистить переписку', 'Нить забудет, о чём говорили', 'Stylist.dc.html', tone='#6b5e64') + '</div></section>')
save('StylistAbout', f'{NAME}: про стилиста', [header(), thread([INTRO, Q1, A1])], extra=about)

# сбои и границы
save('StylistDecline', f'{NAME}: вне стиля', [header(), thread([INTRO,
     mine('Что скроет живот?', '21:15'),
     theirs('Про фигуру не советую. Могу подобрать образ под повод или то, в чём удобно весь день.', '21:15')]),
     chips(['Образ под повод', 'Удобно на весь день', 'Что надеть завтра']), composer()])
err = ('<div style="align-self: flex-start; max-width: 82%; margin-top: 12px; box-sizing: border-box; padding: 10px 14px; background: #ece0e5; border-radius: 20px 20px 20px 6px; display: flex; flex-direction: column; gap: 2px">'
       '<span style="font-size: 15px; line-height: 21px">Не получилось ответить</span>'
       '<a href="StylistThinking.dc.html" style="display: flex; align-items: center; min-height: 32px; font-size: 15px; font-weight: 600; color: #a8425f; text-decoration: none">Повторить</a></div>')
# вопрос остаётся в ленте, поле свободно
save('StylistError', f'{NAME}: ошибка ответа', [header(), thread([INTRO, Q1, err]), composer()])
OFF_CHIP = ('<div style="flex: none; display: flex; justify-content: center; padding: 8px 0 0">'
            '<span style="display: flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; background: #272128; color: #fdf7f9; font-size: 13px; line-height: 17px; font-weight: 600">'
            '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #fdf7f9; stroke-width: 2.2; stroke-linecap: round"><path d="M3 3l18 18M8.5 16.5a5 5 0 0 1 7 0M5 12.6a10 10 0 0 1 4.2-2.4M19 12.6a10 10 0 0 0-2.4-1.7M2 8.8a15 15 0 0 1 4.3-2.6M22 8.8A15 15 0 0 0 11 5"/></svg>Нет связи</span></div>')
save('StylistOffline', f'{NAME}: нет сети', [header(), OFF_CHIP, thread([Q1, A1, mine('А если будет дождь?', '', note='Отправлю, когда будет связь')]),
     chips(['Ещё варианты', 'Попроще', 'Что накинуть сверху'], dim=True), composer()])
off_plate = ('<div style="flex: none; margin: 8px 16px 34px; padding: 14px 16px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; display: flex; flex-direction: column; gap: 10px">'
             f'<span style="font-size: 15px; line-height: 21px">{NAME} работает через сервис за рубежом, а он выключен в «Данных и приватности».</span>'
             '<a href="ProfilePrivacy.dc.html" style="height: 48px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 15px; font-weight: 600">Включить</a></div>')
save('StylistOff', f'{NAME}: сервисы за рубежом выключены', [header(), thread([INTRO], center=True), off_plate])

# 12а′ · дольше обычного (через 20 с): статус остаётся, строка-подсказка, можно уйти
save('StylistLong', f'{NAME}: дольше обычного', [header(), thread([INTRO, Q1,
     theirs('<span class="ob-pulse" style="color: #6b5e64">Собираю образы</span>', ''), looks(skel(), skel(), skel()),
     '<div style="align-self: center; margin-top: 12px; padding: 8px 14px; border-radius: 999px; background: #ece0e5; font-size: 13px; line-height: 18px; color: #4a4046; text-align: center">Дольше обычного. Ответ придёт сюда, можно уйти с экрана</div>']),
     composer()])
# 12б″ · длинный ответ: не больше трёх пузырей и одного вложения; лента встаёт на начало ответа
save('StylistLongAnswer', f'{NAME}: длинный ответ', [header(), thread([
     mine('Собери мне капсулу на неделю в офис', '09:02'),
     theirs('На неделю хватит пяти твоих вещей: пальто, свитер, платье, джинсы и кроссовки. Вот как они складываются.', '09:02'),
     theirs('Понедельник и четверг: свитер с джинсами. Вторник: платье под пальто. Среда: пальто с джинсами. Пятница: платье, если вечером планы.', '09:02', mt=6),
     looks(look('casual'), look('party'), look('coatjeans')),
     theirs('Не хватает одной вещи: закрытых туфель к платью. Без них в дождь неудобно.', '09:03', mt=6), need('dress', 'sneakers', 'К платью не хватает закрытой обуви')]),
     chips(['Попроще', 'Без платья', 'Ещё варианты']), composer()])
# 12′ · клавиатура открыта: чипы прячутся, поле над клавиатурой, последний ответ виден
KEYS = ('<div aria-hidden="true" style="flex: none; height: 262px; margin: 0 -24px -34px; padding: 8px 6px 0; box-sizing: border-box; background: #d1cbd0; display: flex; flex-direction: column; gap: 10px">'
        + ''.join('<div style="display: flex; justify-content: center; gap: 4px">' + ''.join(f'<span style="width: {w}px; height: 42px; border-radius: 6px; background: {"#b9b1b8" if k in ("⇧", "⌫", "123", "пробел", "↵") else "#fdf7f9"}; display: flex; align-items: center; justify-content: center; font-size: {13 if len(k) > 1 else 17}px; color: #272128">{k}</span>' for k, w in r) + '</div>'
                  for r in ([(c, 27) for c in 'йцукенгшщзхъ'], [(c, 27) for c in 'фывапролджэ'], [('⇧', 38)] + [(c, 27) for c in 'ячсмитьбю'] + [('⌫', 38)], [('123', 56), ('пробел', 190), ('↵', 70)]))
        + '</div>')
save('StylistKeyboard', f'{NAME}: клавиатура', [header(), thread([Q1, a1()]),
     composer(text='А если пойдёт дождь', send_on=True).replace('padding: 8px 16px 34px', 'padding: 8px 16px 10px'), KEYS])
# 12м′ · долгое нажатие на ответ: «Скопировать», «Плохой ответ»
menu = ('<div style="align-self: flex-start; display: flex; gap: 8px; margin-top: 8px">'
        + ''.join(f'<button type="button" style="height: 40px; padding: 0 14px; border: 0; border-radius: 12px; background: #272128; color: #fdf7f9; font: inherit; font-size: 14px; font-weight: 600">{t}</button>' for t in ('Скопировать', 'Плохой ответ')) + '</div>')
save('StylistBadAnswer', f'{NAME}: плохой ответ', [header(), thread([INTRO, Q1,
     a1().replace('<div style="align-self: flex-start; max-width: 82%; margin-top: 12px; box-sizing: border-box; padding: 9px 13px; background: #fdf7f9; border: 1px solid #e6d6dc;', '<div style="align-self: flex-start; max-width: 82%; margin-top: 12px; box-sizing: border-box; padding: 9px 13px; background: #fdf7f9; border: 1px solid #e6d6dc; box-shadow: 0 0 0 2px #a8425f;', 1), menu]),
     chips(['Ещё варианты', 'Попроще']), composer()])

# Сегодня 9б↓: «Спросить стилиста про образ» ведёт во вход с «Сегодня»
ts = P + 'TodayScroll.dc.html'; s = open(ts).read()
if 'href="Stylist.dc.html"' in s:
    open(ts, 'w').write(s.replace('href="Stylist.dc.html"', 'href="StylistFromToday.dc.html"'))

# ---- дерево на холсте: под деревом профиля
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Разговор: знакомство, вопрос, ответ', [
   ('StylistRef', f'12 · {NAME}', S(f'Шапка мессенджера: аватарка (игла с ниткой) и имя «{NAME}», без подписи (владелец 15.10). Знакомство без карточки: «ИИ-стилист», что вижу (Шкаф, сохранённое, мерки), что подскажу, про фигуру, питание и здоровье не советую. Над полем быстрые вопросы. Таб-бара нет.', 'Готовое в один тап: подборок на входе нет (решение 15.10), быстрый вопрос сразу отправляется.', 'Тап по шапке: «Про стилиста» (12м). Быстрый вопрос: 12а. Скрепка: 12в′.')),
   ('StylistThinking', '12а · Думает', S('Её вопрос; в пузыре стилиста настоящий статус сервера («Смотрю Шкаф», «Собираю образы», «Подбираю в магазинах»), скелетоны плиток.', 'Без бесконечного спиннера и процентов.', 'Через 20 с «Дольше обычного. Ответ придёт сюда, можно уйти», готовый ответ пушем. Через 60 с ошибка (12к).')),
   ('StylistAnswer', '12б · Ответ', S('«Почему так» одной репликой (погода, повод), плитки образов как на полке Шкафа, под каждой «Не очень» и ♥, строка «К пальто не хватает сумки · Есть в магазинах-партнёрах». Уточнения чипами.', 'Первичен образ из своих вещей, покупка только как «не хватает», без цены и бренда.', '♥: образ в Шкаф. «Не очень»: 12б′. Плитка: карточка образа. «Не хватает»: товар 11п или лента с запросом; erid только в шторке 13и.')),
   ('StylistPhoto', '12в · Вопрос с фото', S('Её фото вещи с «С чем носить?», ответ про вещь и сочетания из её Шкафа; чип «Добавить жилет в Шкаф».', 'Самый частый живой вопрос: «вот вещь, что к ней».', 'Чип добавляет вещь нынешним путём.')),
   ('StylistAttach', '12в′ · Скрепка', S('Шторка «Покажи вещь или образ»: «Снять», «Из галереи», «Из Шкафа»; «Отвечу про вещь и сочетания, не про фигуру».', 'Нынешняя шторка фото из чата сделки, другой текст.', 'Выбрала: фото в поле вопроса (12в).'))]),
 ('Реакции и память (владелец 15.10)', [
   ('StylistMeh', '12б′ · «Не очень» на образе', S('Образ гаснет, кнопка «Не очень» залита; «Учту. Что не так с этим образом?» и причины чипами, как на «Сегодня»: «Не мой стиль», «Не по погоде», «Слишком смело», «Другой вариант».', 'Отказ от образа без объяснений, но с поводом уточнить; реакция уходит в память и профиль.', 'Причина: следующий ответ её учитывает. Повторный тап по «Не очень» снимает.')),
   ('StylistWeek', '12о · Через неделю', S('Переписка с прошлой недели над плашкой «Сегодня»; на новый вопрос «Помню платье с пальто к выставке. На день рождения можно смелее: то же платье, но с сумкой».', 'Нить помнит всё, о чём говорили: история копится в профиле и уходит с каждым новым вопросом (владелец 15.10).', '«Очистить переписку» в «Про Нить»: Нить забывает.'))]),
 ('Из чего собирает (решение владельца 15.10)', [
   ('StylistSaved', '12г · Своих вещей нет', S('«Своих вещей в Шкафу пока нет, поэтому собираю из того, что ты сохранила в магазинах»; образы с меткой сумки; пунктир «Снять свою вещь».', 'Свои в приоритете, нет своих: из сохранённого (♥ «Из магазинов»). Честно говорит, из чего собрано.', 'Пунктир: шторка «+ Вещь».')),
   ('StylistNothing', '12д · Ни своих, ни сохранённого', S('«Нужно хоть что-то одно» и три пути: «Собрать мудборд», «Снять свою вещь», «Полистать магазины»; чип «Подбери базу из магазинов».', 'Не отказ: стилист сам предлагает, с чего начать.', 'Каждая строка ведёт в свой путь; чип отвечает базой из магазинов.'))]),
 ('Входы и «Про стилиста»', [
   ('StylistEntryItem', '12е · Вход из вещи', S(f'Карточка своей вещи (11д): под «С чем носить» строка «Спросить {NAME}, с чем носить».', 'Самый сильный вход: вопрос уже понятен (гейт product).', 'Тап: 12ж.')),
   ('StylistFromItem', '12ж · «С чем носить» вещь', S('Полоса «Пальто с поясом ×» под шапкой (itemBar чата сделки), вопрос отправлен сам, ответ образами и «не хватает».', 'Контекст виден, «×» убирает его.', 'Как 12б.')),
   ('StylistFromToday', '12з · Вход с «Сегодня»', S('Полоса «Про образ на сегодня» с тремя вещами; чипы «Чем заменить кроссовки», «Что накинуть сверху», «Наряднее»; поле «Спросить про этот образ».', 'Кнопка «Спросить стилиста про образ» на 9б↓ ведёт сюда.', 'Вопрос: 12а.')),
   ('StylistAbout', f'12м · Про {NAME}', S(f'Шторка: аватарка, «ИИ-стилист · отвечает сразу», «Ответы формирует ИИ»; «Что вижу» (Шкаф, сохранённое, мерки и переписку; без фото в полный рост), «Чего не делаю»; «Как работают подборки», «Очистить переписку · Нить забудет, о чём говорили».', 'Раскрытие ИИ и правила рекомендаций (ст. 10.2-2 149-ФЗ) в одном месте: в шапке подписи нет, ИИ назван в знакомстве и здесь.', 'В следующем MVP эта же шторка становится выбором стилиста: живые с фото и «отвечает в течение N часов» под строкой Нить.'))]),
 ('Мелочи (владелец 19.10: доделать)', [
   ('StylistLong', '12а′ · Дольше обычного', S('Через 20 с под скелетонами плашка «Дольше обычного. Ответ придёт сюда, можно уйти с экрана»; статус сервера остаётся.', 'Не держать её на экране; готовый ответ приходит пушем «Нить ответила».', 'Ответ пришёл: 12б. Через 60 с: ошибка 12к.')),
   ('StylistLongAnswer', '12б″ · Длинный ответ', S('«Собери капсулу на неделю»: три пузыря (что берём, как складывается по дням, чего не хватает), один ряд образов, одна строка «не хватает».', 'Потолок длины: не больше трёх пузырей и одного вложения; лента встаёт на начало ответа, а не на конец.', 'Уточнения чипами.')),
   ('StylistKeyboard', '12′ · Клавиатура', S('Поле поднято над клавиатурой, быстрые вопросы спрятаны, последний ответ виден над полем, отправка активна.', 'Печатает редко, но когда печатает, видит, на что отвечает.', 'Отправила: 12а.')),
   ('StylistBadAnswer', '12м′ · Долгое нажатие', S('Ответ обведён, под ним «Скопировать» и «Плохой ответ».', 'Тихая оценка без звёздочек; «Плохой ответ» уходит в память Нити и в охранную метрику.', '«Плохой ответ»: чипы причин, как у «Не очень» на образе.'))]),
 ('Сбои и границы', [
   ('StylistDecline', '12и · Вне стиля', S('«Что скроет живот?» → «Про фигуру не советую. Могу подобрать образ под повод или то, в чём удобно весь день»; чипы-развороты.', 'Граница без осуждения и без отказа разговаривать.', 'Чип: обычный ответ.')),
   ('StylistError', '12к · Ошибка', S('Плашка «Не получилось ответить» и «Повторить», вопрос остаётся в ленте.', 'Не терять вопрос.', '«Повторить»: 12а.')),
   ('StylistOffline', '12л · Нет сети', S('Сверху «Нет связи», переписка из кэша, её новый вопрос с меткой «Отправлю, когда будет связь», чипы приглушены.', 'Читать прошлое можно и без сети.', 'Связь вернулась: вопрос уходит сам.')),
   ('StylistOff', '12н · «Сервисы за рубежом» выключены', S(f'Вместо поля: «{NAME} работает через сервис за рубежом, а он выключен в „Данных и приватности“» и «Включить».', 'Одно согласие (решение 15.10), без него стилист не работает.', '«Включить»: 15г.'))]),
]
c = json.load(open(P + 'canvas.json')); b = c['boards']
fp = b['FlowProfile.dc.html']
FX, FY = -120, fp['y'] + fp['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
# StylistRef — зеркало главного экрана (он сам живёт в полосе вкладок как «12 · Стилист»)
open(P + 'StylistRef.dc.html', 'w').write(open(P + 'FeedRef.dc.html').read().replace('name="Feed"', 'name="Stylist"').replace('Лента вещей (это 13)', f'{NAME} (это 12)'))
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Стилист «{NAME}» (рабочее имя): переписка с одним стилистом, как с контактом в мессенджере. В 2.0 только ИИ; каркас общий с живыми стилистами следующего MVP: шапка-персона, одинаковые пузыри, шторка «Про стилиста» станет выбором. Как стилист думает, решаем позже. Детали из чата сделки и Шкафа.</div>')
for r, (rt, row_) in enumerate(ROWS):
    parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: {tops[r] - FY - 116}px; {UNB}; font-size: 26px; line-height: 32px; color: #fdf7f9">{rt}</div>')
    for col, (scr, title, cp) in enumerate(row_):
        key = scr + '.dc.html'
        e = b.get(key, {}); e.update(x=col * PC, y=tops[r], w=W, h=H, title=title, is_interactive=True); b[key] = e
        if key not in c['order']: c['order'].append(key)
        parts.append(card(lx(col) + W + 24, tops[r] - FY + 16, title.split(' · ', 1)[-1], cp))
for r, col, text in [(0, 0, 'быстрый вопрос'), (0, 1, 'ответ готов'), (2, 0, 'нет и сохранённого'), (3, 0, 'тап по строке'), (4, 0, 'ждёт')]:
    y = tops[r] - FY + 560; x = lx(col) + W; n = PC - W - 1
    A.seg(True, x, y, n, '#b9a6ae')
    w = len(text) * 9 + 12
    parts.append(label(text, x + n // 2 - w // 2, y - 34, w, '#e6d6dc'))
open(P + 'FlowStylist.dc.html', 'w').write(doc(f'{NAME}: состояния', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowStylist.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': f'Стилист {NAME}: состояния'}
o = [x for x in c['order'] if x != 'FlowStylist.dc.html']
o.insert(o.index('StylistRef.dc.html'), 'FlowStylist.dc.html'); c['order'] = o
b['Stylist.dc.html']['title'] = f'12 · Стилист {NAME}'
c['notes']['stylist_tree'] = {'x': 0, 'y': FY - 260, 'text': f'Стилист {NAME}: состояния', 'kind': 'title1', 'maxW': FW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('tree at', FX, FY, FW, FH, _NEW)
