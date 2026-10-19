# «Сегодня» с героем-примеркой: состояния 8–9з, прокрутка, «Не очень», доска-объяснение.
import sys, importlib.util, os
P = sys.argv[1] + '/project/'
spec = importlib.util.spec_from_file_location('bt', os.path.join(os.path.dirname(__file__), 'build_today.py'))
# берём помощники из прежнего генератора, не запуская его целиком
src = open(spec.origin).read()
helpers = src[:src.index("screens = {}")]
ns = {'__name__': 'helpers', 'sys': sys}
sys_argv = sys.argv
exec(compile(helpers, 'helpers', 'exec'), ns)
g = ns
page, ic, thumbs, dashed, row, nav, header, chips_prisms = g['page'], g['ic'], g['thumbs'], g['dashed'], g['row'], g['nav'], g['header'], g['chips_prisms']
UNB, SHADOW = g['UNB'], g['SHADOW']
TRY, MOOD, SW, JE, CO, DR, SN, BG = g['TRY'], g['MOOD'], g['SW'], g['JE'], g['CO'], g['DR'], g['SN'], g['BG']
HER = '/_blob/abc6db1bb16956ee6dedeeb31dccce26'
D1, D2, DW = ('Вторник, 14 октября', 'Казань · +8°, дождь'), ('Среда, 15 октября', 'Казань · +8°, дождь'), ('Вторник, 21 октября', 'Казань · +6°, дождь')
HERO_ROOT = "position: relative; width: 390px; height: 844px; background: #141113; color: #ffffff; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
CSS_HERO = ('.td-in{animation:td-in 600ms cubic-bezier(.16,1,.3,1) both}\n@keyframes td-in{from{transform:scale(1.04)}to{transform:none}}\n'
            '.td-ask{animation:td-ask 320ms cubic-bezier(.16,1,.3,1) 400ms backwards}\n@keyframes td-ask{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}\n'
            '.td-like{animation:td-breath 600ms cubic-bezier(.16,1,.3,1) 1100ms 1}\n'
            '@keyframes td-breath{0%,100%{transform:none}50%{transform:scale(1.04)}}\n'
            '@media (prefers-reduced-motion: reduce){.td-in,.td-like{animation:none}.td-ask{animation:td-fade 320ms linear 400ms backwards}}\n@keyframes td-fade{from{opacity:0}to{opacity:1}}\n')
def hero_page(title, body):
    return g['page'](title, body, root=HERO_ROOT).replace('</style>', CSS_HERO + '</style>', 1)

SHADE = ('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 140px; background: linear-gradient(rgba(20,17,19,.6), rgba(20,17,19,0))"></div>'
         '<div style="position: absolute; left: 0; top: 340px; width: 390px; height: 380px; background: linear-gradient(rgba(20,17,19,0), rgba(20,17,19,.86) 58%)"></div>')
TSH = 'text-shadow: 0 1px 8px rgba(0,0,0,.35)'
def hero_img(src=TRY, alt='Ты в образе на сегодня', anim=True):
    cls = ' class="td-in"' if anim else ''
    return f'<img{cls} src="{src}" alt="{alt}" style="position: absolute; left: 0; top: 0; width: 390px; height: 720px; object-fit: cover; object-position: 50% 18%">'
def top(date, place):
    return (f'<div style="position: absolute; left: 24px; right: 76px; top: 58px; display: flex; flex-direction: column; {TSH}">'
            f'<span style="font-size: 14px; line-height: 20px; font-weight: 600">{date}</span><span style="font-size: 14px; line-height: 20px; color: rgba(255,255,255,.86)">{place}</span></div>'
            f'<button type="button" aria-label="Профиль" style="position: absolute; right: 16px; top: 54px; width: 44px; height: 44px; border: 0; border-radius: 22px; background: rgba(20,17,19,.35); display: flex; align-items: center; justify-content: center">{ic("user", 22, "#ffffff", 1.7)}</button>')
HEART = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff; stroke: none"><path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"/></svg>'
def ask(meh='TodayNotQuite.dc.html', like='TodayLiked.dc.html'):
    return ('<div class="td-ask"><p style="margin: 20px 0 0; font-size: 17px; line-height: 22px; font-weight: 600">Как тебе?</p>'
            '<div style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); gap: 10px; margin-top: 12px">'
            f'<a href="{meh}" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Не очень</a>'
            f'<a href="{like}" class="td-like" style="height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #a8425f; color: #ffffff; text-decoration: none; font-size: 17px; font-weight: 700; box-shadow: inset 0 0 0 1.5px rgba(245,198,166,.55), 0 2px 6px rgba(0,0,0,.2), 0 16px 36px -10px rgba(210,113,142,.7)">{HEART}Нравится</a>'
            '</div></div>')
def bottom(h1, reason, tail):
    return (f'<section aria-label="Образ на сегодня" style="position: absolute; left: 24px; right: 24px; bottom: 164px; display: flex; flex-direction: column">'
            f'<h1 style="margin: 0; {UNB}; font-size: 30px; line-height: 34px; {TSH}">{h1}</h1>'
            f'<p style="margin: 6px 0 0; font-size: 14px; line-height: 20px; color: rgba(255,255,255,.86); text-wrap: pretty">{reason}</p>{tail}</section>')
def peek(srcs, skeleton=False):
    if skeleton:
        tiles = ''.join('<span style="flex: none; width: 56px; height: 70px; border-radius: 10px; background: #ece0e5"></span>' for _ in range(4))
    else:
        tiles = ''.join(f'<img src="{s}" alt="" style="flex: none; width: 56px; height: 70px; border-radius: 10px; object-fit: cover">' for s in srcs)
    return ('<a href="TodayScroll.dc.html" aria-label="Вещи образа, листай вниз" style="position: absolute; left: 0; right: 0; top: 704px; bottom: 0; box-sizing: border-box; padding: 16px 24px 0; background: #f4ebef; border-radius: 24px 24px 0 0; display: flex; gap: 8px; text-decoration: none">'
            + tiles + '</a>')
LOOK3 = [SW, JE, CO]
def hero_screen(fname, title, date, place, h1, reason, tail, srcs=LOOK3, img=None, skeleton=False, anim=True):
    body = '\n'.join([hero_img(img or TRY, anim=anim), SHADE, top(date, place), bottom(h1, reason, tail), peek(srcs, skeleton), nav(fname)])
    open(P + fname, 'w').write(hero_page(title, body))

WHITE_BTN = lambda t, href, icon='cam': (f'<a href="{href}" style="margin-top: 20px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #fdf7f9; color: #272128; text-decoration: none; font-size: 16px; font-weight: 600">{ic(icon, 18, "#272128")}{t}</a>')
GLASS_LINE = lambda left, right_t, right_h: (f'<div style="margin-top: 20px; display: flex; align-items: center; justify-content: space-between; min-height: 56px; box-sizing: border-box; padding: 0 6px 0 16px; border-radius: 13px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.24)">'
                                             f'<span style="font-size: 15px; line-height: 20px; font-weight: 600">{left}</span>'
                                             f'<a href="{right_h}" style="display: flex; align-items: center; min-height: 44px; padding: 0 10px; color: #ffffff; font-size: 14px; font-weight: 600">{right_t}</a></div>')

# 8 · день 1, образ уже в Шкафу
hero_screen('TodayNew.dc.html', 'Сегодня: день 1', *D1, 'Твой первый образ', 'Он уже в Шкафу. Сфотографируй одну свою вещь, и соберу образы с ней.',
            WHITE_BTN('Снять свою вещь', 'AddSheet.dc.html'), anim=False)
# 9 · утро 2-го дня, своих нет
hero_screen('TodayDay2.dc.html', 'Сегодня: утро 2-го дня', *D2, 'Сегодня', 'Дождь и +8: пальто сверху. Собрано из того, что ты отметила.', ask())
# 9а · первая своя вещь
hero_screen('TodayFirstItem.dc.html', 'Сегодня: первая своя вещь', *D2, 'Сегодня', 'Твои джинсы, а свитер и пальто из отмеченного. Под дождь.', ask())
# 9б · шкаф наполнен
hero_screen('Today.dc.html', 'Сегодня', *DW, 'Сегодня', 'Дождь и +6: пальто сверху, кроссовки оставь дома.', ask())
# 9в · после «Нравится»
hero_screen('TodayLiked.dc.html', 'Сегодня: после «Нравится»', *DW, 'Сегодня', 'Дождь и +6: пальто сверху, кроссовки оставь дома.',
            GLASS_LINE('♥ В Шкафу · Завтра подберу другой', 'Отменить', 'Today.dc.html'), anim=False)
# 9д · загрузка
status = ('<p role="status" style="margin: 20px 0 0; display: flex; align-items: center; gap: 8px; font-size: 15px; line-height: 20px; font-weight: 600">'
          '<span class="ob-pulse" aria-hidden="true" style="width: 8px; height: 8px; border-radius: 4px; background: #f5c6a6"></span>Примеряю образ на сегодня</p>')
hero_screen('TodayLoading.dc.html', 'Сегодня: загрузка', *D2, 'Сегодня', 'Пальто, свитер и джинсы. Почти готово.', status, img=HER, skeleton=True, anim=False)
# 9е · нет связи, вчерашний образ из кэша
off_top = ('<span style="position: absolute; left: 24px; top: 108px; padding: 4px 12px 5px; border-radius: 999px; background: rgba(20,17,19,.55); font-size: 12px; line-height: 16px; font-weight: 600">Нет связи · показываю вчерашний образ</span>')
retry = ('<a href="TodayDay2.dc.html" style="margin-top: 20px; height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Повторить</a>')
body = '\n'.join([hero_img(anim=False), SHADE, top('Среда, 15 октября', 'Казань'), off_top, bottom('Вчерашний образ', 'Новый соберу, как только появится сеть.', retry), peek(LOOK3), nav('TodayOffline.dc.html')])
open(P + 'TodayOffline.dc.html', 'w').write(hero_page('Сегодня: нет связи', body))
# 9ж · нет города
body = '\n'.join([hero_img(), SHADE,
    top('Вторник, 21 октября', '<a href="CityPick.dc.html" style="color: #ffffff; font-weight: 600">Указать город</a>'),
    bottom('Сегодня', 'Пальто сверху, свитер под него. С погодой подберу точнее.', ask()), peek(LOOK3), nav('TodayNoCity.dc.html')])
open(P + 'TodayNoCity.dc.html', 'w').write(hero_page('Сегодня: нет города', body))

# 8в · без фото: та же рамка, розовая
nop = '\n'.join([
    '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 720px; background: #9b3a57"></div>',
    '<div style="position: absolute; left: 0; right: 0; top: 120px; display: flex; flex-direction: column; align-items: center; gap: 8px">'
    + ''.join(f'<img src="{s}" alt="" style="width: 132px; height: 112px; border-radius: 14px; object-fit: cover">' for s in LOOK3) + '</div>',
    top(*D1).replace('rgba(20,17,19,.35)', 'rgba(20,17,19,.2)'),
    f'<section aria-label="Образ без фото" style="position: absolute; left: 24px; right: 24px; bottom: 164px; display: flex; flex-direction: column; color: #f4efe4">'
    f'<h1 style="margin: 0; {UNB}; font-size: 30px; line-height: 34px">Образ собран. Не хватает тебя</h1>'
    '<p style="margin: 8px 0 0; font-size: 14px; line-height: 20px; color: #f4efe4">Одно фото в полный рост, и примерю на тебе.</p>'
    + WHITE_BTN('Сфотографироваться', 'Photo.dc.html') + '</section>',
    peek([SW, JE, CO]), nav('TodayNoPhoto.dc.html')])
open(P + 'TodayNoPhoto.dc.html', 'w').write(hero_page('Сегодня: без фото', nop))

# 9б↓ · прокрутка и 9з · событие
def item_row(src, name, sub, dashed_box=False, href='RevealWhere.dc.html'):
    lead = (f'<img src="{src}" alt="" style="flex: none; width: 48px; height: 60px; border-radius: 10px; object-fit: cover">' if not dashed_box else
            '<span style="flex: none; width: 48px; height: 60px; box-sizing: border-box; border: 1.5px dashed #b9a6ae; border-radius: 10px"></span>')
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; min-height: 72px; border-bottom: 1px solid #e6d6dc; text-decoration: none; color: #272128">{lead}'
            f'<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 16px; line-height: 21px; font-weight: 600">{name}</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span>{ic("chev", 18, "#6b5e64", 2)}</a>')
mini_head = ('<div style="display: flex; align-items: center; gap: 12px; margin-top: 4px; min-height: 44px">'
             f'<a href="Today.dc.html" aria-label="Наверх, к образу" style="flex: none; display: block; width: 32px; height: 40px; border-radius: 8px; overflow: hidden"><img src="{TRY}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 20%"></a>'
             '<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 17px; line-height: 22px; font-weight: 600">Сегодня</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Вторник, 21 октября · +6°, дождь</span></span>'
             f'<button type="button" aria-label="Профиль" style="flex: none; width: 44px; height: 44px; border-radius: 22px; border: 0; background: #ece0e5; display: flex; align-items: center; justify-content: center">{ic("user", 22, "#272128", 1.7)}</button></div>')
items_block = ('<b style="margin-top: 16px; font-size: 16px; line-height: 21px">В образе</b><div style="display: flex; flex-direction: column; margin-top: 4px">'
               + item_row(CO, 'Пальто с поясом', 'Твоя', href='Wardrobe.dc.html') + item_row(SW, 'Свитер оверсайз', 'Твоя', href='Wardrobe.dc.html')
               + item_row(JE, 'Прямые джинсы', 'Твоя', href='Wardrobe.dc.html') + item_row(None, 'Не хватает: закрытые ботинки', 'в магазинах Казани', True, 'FeedQuery.dc.html') + '</div>')
why_block = (chips_prisms('Мой стиль').replace('margin-bottom: 10px', 'margin-top: 18px')
             + '<p style="margin: 10px 0 0; font-size: 16px; line-height: 24px; text-wrap: pretty">Дождь и +6: пальто сверху, свитер под него. Кроссовки оставь дома, к пальто подойдут закрытые ботинки.</p>')
next_step = (f'<a href="Stylist.dc.html" style="margin-top: 16px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600; {SHADOW}">{ic("prism", 18, "#ffffff")}Спросить стилиста про образ</a>')
scroll_root = g['ROOT']
open(P + 'TodayScroll.dc.html', 'w').write(page('Сегодня: прокрутка', '\n'.join([mini_head, items_block, why_block, next_step, nav('TodayScroll.dc.html')]), root=scroll_root))
CALTILE = g['CALTILE']
close = f'<button type="button" aria-label="Скрыть анонс" style="flex: none; width: 44px; height: 44px; border: 0; border-radius: 12px; background: transparent; display: flex; align-items: center; justify-content: center">{ic("x", 18, "#6b5e64", 2)}</button>'
event_row = ('<div style="display: flex; align-items: center; gap: 4px; margin-top: 12px; min-height: 64px; box-sizing: border-box; padding: 0 6px 0 0; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px">'
             f'<a href="Today.dc.html" style="flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; min-height: 62px; padding: 10px 0 10px 12px; box-sizing: border-box; text-decoration: none; color: #272128">{CALTILE}'
             '<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">Субботний своп в Казани</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Кремлёвская, 21 · сб, 14:00</span></span></a>' + close + '</div>')
open(P + 'TodayEvent.dc.html', 'w').write(page('Сегодня: анонс события', '\n'.join([mini_head, event_row, items_block, why_block.replace('margin-top: 18px', 'margin-top: 14px'), nav('TodayEvent.dc.html')]), root=scroll_root))

# 9г · «Не очень»: шторка поверх героя
def combo(items, sel):
    ring = 'box-shadow: 0 0 0 2px #fdf7f9, 0 0 0 4px #9b3a57' if sel else 'box-shadow: inset 0 0 0 1px #e6d6dc'
    return (f'<button type="button" aria-pressed="{"true" if sel else "false"}" style="padding: 0; border: 0; background: transparent; display: flex; flex-direction: column">'
            f'<span style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-template-rows: repeat(2, minmax(0, 1fr)); gap: 4px; height: 132px; box-sizing: border-box; padding: 5px; background: #ece0e5; border-radius: 14px; {ring}">'
            f'<img src="{items[0]}" alt="" style="grid-row: 1 / 3; width: 100%; height: 100%; border-radius: 9px; object-fit: cover">'
            f'<img src="{items[1]}" alt="" style="width: 100%; height: 100%; border-radius: 9px; object-fit: cover"><img src="{items[2]}" alt="" style="width: 100%; height: 100%; border-radius: 9px; object-fit: cover"></span></button>')
def chip(t): return f'<button type="button" aria-pressed="false" style="height: 44px; padding: 0 14px; border: 0; border-radius: 999px; background: #fdf7f9; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; font: inherit; font-size: 14px; font-weight: 600">{t}</button>'
nq = '\n'.join([hero_img(anim=False), SHADE,
    '<a href="Today.dc.html" aria-label="Закрыть" style="position: absolute; inset: 0; background: rgba(20,17,19,.42)"></a>',
    '<section role="dialog" aria-label="Что не так" style="position: absolute; left: 0; right: 0; bottom: 0; box-sizing: border-box; padding: 10px 24px 34px; background: #fdf7f9; color: #272128; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">',
    '<span style="align-self: center; width: 36px; height: 4px; border-radius: 2px; background: #d9c6ce"></span>',
    '<h2 style="margin: 18px 0 0; font-size: 22px; line-height: 28px; font-weight: 700">Что не так?</h2>',
    '<p style="margin: 4px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">Можно не отвечать, завтра учту.</p>',
    '<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px">' + chip('Не мой стиль') + chip('Не по погоде') + chip('Слишком смело') + chip('Нет таких вещей') + '</div>',
    '<b style="margin-top: 20px; font-size: 16px; line-height: 21px">Другие сочетания</b>',
    '<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 10px">' + combo([DR, CO, SN], True) + combo([SW, JE, BG], False) + combo([CO, JE, SN], False) + '</div>',
    f'<a href="Today.dc.html" style="margin-top: 18px; height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600; {SHADOW}">Примерить это сочетание</a>',
    '</section>'])
open(P + 'TodayNotQuite.dc.html', 'w').write(hero_page('Сегодня: «Не очень»', nq))

for f in ('TodayWorn.dc.html', 'TodayOutOfLooks.dc.html'):
    if os.path.exists(P + f): os.remove(P + f)
print('ok')
