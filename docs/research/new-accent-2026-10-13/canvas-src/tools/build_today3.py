# «Сегодня» v2 по гейтам 14.10: все состояния главного экрана, единый каркас героя.
import sys, os, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_today.py')).read()
g = {'__name__': 'h', 'sys': sys}
exec(compile(src[:src.index("screens = {}")], 'h', 'exec'), g)
P = sys.argv[1] + '/project/'
page, ic, nav0, chips_prisms, CALTILE = g['page'], g['ic'], g['nav'], g['chips_prisms'], g['CALTILE']
UNB, SHADOW = g['UNB'], g['SHADOW']
TRY, MOOD, SW, JE, CO, DR, SN, BG = g['TRY'], g['MOOD'], g['SW'], g['JE'], g['CO'], g['DR'], g['SN'], g['BG']
HER = '/_blob/abc6db1bb16956ee6dedeeb31dccce26'
D1 = ('Среда, 14 октября', 'Казань · +8°, дождь'); D2 = ('Четверг, 15 октября', 'Казань · +8°, дождь')
DW = ('Среда, 21 октября', 'Казань · +6°, дождь'); DS = ('Суббота, 24 октября', 'Казань · +4°, сухо')
ROOT = "position: relative; width: 390px; height: 844px; background: #141113; color: #ffffff; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
CSS = ('.td-in{animation:td-in 600ms cubic-bezier(.16,1,.3,1) both}\n@keyframes td-in{from{transform:scale(1.04)}to{transform:none}}\n'
       '.td-ask{animation:td-ask 320ms cubic-bezier(.16,1,.3,1) 400ms backwards}\n@keyframes td-ask{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}\n'
       '.td-like{animation:td-breath 600ms cubic-bezier(.16,1,.3,1) 1100ms 1}\n@keyframes td-breath{0%,100%{transform:none}50%{transform:scale(1.04)}}\n'
       '.wk-play{animation:wk-play 5s ease-in-out 600ms 1}\n@keyframes wk-play{0%,100%{transform:none}50%{transform:scale(1.035) translateY(-6px)}}\n'
       '@keyframes td-fade{from{opacity:0}to{opacity:1}}\n'
       '@media (prefers-reduced-motion: reduce){.td-in,.td-like,.wk-play{animation:none}.td-ask{animation:td-fade 320ms linear 400ms backwards}}\n')
def hpage(title, body): return page(title, body, root=ROOT).replace('</style>', CSS + '</style>', 1)

TSH = 'text-shadow: 0 1px 8px rgba(0,0,0,.35)'
SHADE = ('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 190px; background: linear-gradient(rgba(20,17,19,.7) 58%, rgba(20,17,19,0))"></div>'
         '<div style="position: absolute; left: 0; top: 340px; width: 390px; height: 380px; background: linear-gradient(rgba(20,17,19,0), rgba(20,17,19,.86) 58%)"></div>')
LIKE_SH = 'inset 0 0 0 1.5px rgba(245,198,166,.55), 0 2px 6px rgba(0,0,0,.2)'
HEART = lambda c='#ffffff', s=20: f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: {c}; stroke: none"><path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"/></svg>'
SHARE = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 15V4M8 8l4-4 4 4"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/></svg>'

def nav(f, badge=False):
    # впадина диска «Вещь» ложится на розовую полосу «Что на тебе»: цвет тот же, вырез как в приложении
    n = nav0(f)
    if badge:
        n = n.replace('<path d="M9.8 5a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 15.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 8.5"/></svg>Шкаф',
                      '<path d="M9.8 5a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 15.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 8.5"/></svg><span aria-label="1 новый образ" style="position: absolute; margin: -6px 0 0 30px; min-width: 18px; height: 18px; padding: 0 5px; box-sizing: border-box; border-radius: 9px; background: #a8425f; color: #ffffff; font-size: 12px; line-height: 18px; font-weight: 700; text-align: center">1</span>Шкаф', 1)
        assert '1 новый образ' in n
    return n
def btn44(label, icon, right):
    return (f'<button type="button" aria-label="{label}" style="position: absolute; right: {right}px; top: 54px; width: 44px; height: 44px; border: 0; border-radius: 22px; background: rgba(20,17,19,.35); color: #ffffff; display: flex; align-items: center; justify-content: center">{icon}</button>')
_btn44 = btn44
def btn44(label, icon, right):   # аватар ведёт в профиль (§22)
    h = _btn44(label, icon, right)
    if label == 'Профиль':
        h = h.replace('<button type="button" aria-label="Профиль"', '<a href="Profile.dc.html" aria-label="Профиль"', 1)
        h = h[:h.rindex('</button>')] + '</a>' + h[h.rindex('</button>') + len('</button>'):]
    return h
def top(date, place, share=False):
    out = (f'<div style="position: absolute; left: 24px; right: 124px; top: 58px; display: flex; flex-direction: column; {TSH}">'
           f'<span style="font-size: 14px; line-height: 20px; font-weight: 600">{date}</span><span style="font-size: 14px; line-height: 20px">{place}</span></div>'
           + btn44('Профиль', ic('user', 22, '#ffffff', 1.7), 16))
    if share: out += btn44('Поделиться образом', SHARE, 68)
    return out
def ask(meh='TodayNotQuite.dc.html', like='TodayLiked.dc.html', breath=True):
    cls = ' class="td-like"' if breath else ''
    return ('<div class="td-ask"><p style="margin: 20px 0 0; font-size: 17px; line-height: 22px; font-weight: 600">Как тебе?</p>'
            '<div style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); gap: 10px; margin-top: 12px">'
            f'<a href="{meh}" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Не очень</a>'
            f'<a href="{like}"{cls} style="height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #a8425f; color: #ffffff; text-decoration: none; font-size: 17px; font-weight: 700; box-shadow: {LIKE_SH}">{HEART()}Нравится</a>'
            '</div></div>')
def bottom(h1, reason, tail, color='#ffffff', sub_color='rgba(255,255,255,.86)'):
    return (f'<section aria-label="Образ на сегодня" style="position: absolute; left: 24px; right: 24px; bottom: 212px; display: flex; flex-direction: column; color: {color}">'
            f'<h1 style="margin: 0; {UNB}; font-size: 30px; line-height: 34px; text-wrap: balance; {TSH if color == "#ffffff" else ""}">{h1}</h1>'
            f'<p style="margin: 6px 0 0; font-size: 14px; line-height: 20px; color: {sub_color}; text-wrap: pretty">{reason}</p>{tail}</section>')
def white_btn(t, href, icon='cam', mt=20):
    ico = ic(icon, 18, '#272128') if icon else ''
    return f'<a href="{href}" style="margin-top: {mt}px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #fdf7f9; color: #272128; text-decoration: none; font-size: 16px; font-weight: 600">{ico}{t}</a>'
def glass_btn(t, href, mt=10, h=48):
    return f'<a href="{href}" style="margin-top: {mt}px; height: {h}px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; text-decoration: none; font-size: 15px; font-weight: 600">{t}</a>'
def text_link(t, href, mt=4, color='#ffffff'):
    return f'<a href="{href}" style="margin-top: {mt}px; align-self: flex-start; display: flex; align-items: center; min-height: 44px; color: {color}; font-size: 14px; font-weight: 600; text-decoration: none">{t}</a>'
def liked_line(undo='Today.dc.html'):
    return (f'<div style="margin-top: 16px; display: flex; align-items: center; gap: 8px; min-height: 44px">{HEART("#f5c6a6", 20)}'
            '<span style="flex: 1; font-size: 16px; line-height: 21px; font-weight: 600">В Шкафу</span>'
            f'<a href="{undo}" style="display: flex; align-items: center; min-height: 44px; padding: 0 4px; color: #ffffff; font-size: 14px; font-weight: 600">Отменить</a></div>')

def tile(t):
    kind = t[0]
    if kind == 'miss':
        return '<span style="flex: none; width: 44px; height: 56px; box-sizing: border-box; border: 1.5px dashed #b9a6ae; border-radius: 8px"></span>'
    if kind == 'sk':
        return '<span style="flex: none; width: 44px; height: 56px; border-radius: 8px; background: #ece0e5"></span>'
    _, src, own = t
    ring = 'box-shadow: 0 0 0 2px #f4ebef, 0 0 0 4px #272128; ' if own else ''
    return f'<img src="{src}" alt="" style="flex: none; width: 44px; height: 56px; border-radius: 8px; object-fit: cover; {ring}">'
def peek(tiles, title, sub, href='TodayScroll.dc.html'):
    return (f'<a href="{href}" aria-label="{title}: {sub}" style="position: absolute; left: 0; right: 0; top: 656px; bottom: 0; box-sizing: border-box; padding: 12px 24px 0; background: #f4ebef; border-radius: 24px 24px 0 0; display: flex; align-items: flex-start; gap: 8px; text-decoration: none; color: #272128">'
            + ''.join(tile(t) for t in tiles) +
            f'<span style="flex: 1; min-width: 0; margin-left: 6px; display: flex; flex-direction: column"><b style="font-size: 14px; line-height: 19px">{title} ›</b><span style="font-size: 12px; line-height: 16px; color: #6b5e64">{sub}</span></span></a>')
M = lambda s: ('img', s, False)
O = lambda s: ('img', s, True)
MARK3 = [M(SW), M(JE), M(CO)]
img = lambda src=TRY, cls='td-in': f'<img{" class=" + chr(34) + cls + chr(34) if cls else ""} src="{src}" alt="Ты в образе на сегодня" style="position: absolute; left: 0; top: 0; width: 390px; height: 720px; object-fit: cover; object-position: 50% 18%">'
def save(f, title, parts): open(P + f, 'w').write(hpage(title, '\n'.join(parts)))

# 8 · день 1: первый образ, сюда приводит «Нравится» на входе
save('TodayNew.dc.html', 'Сегодня: день 1', [img(cls=None), SHADE, top(*D1, share=True),
    bottom('Твой первый образ', 'Он уже в Шкафу. Завтра утром здесь будет новый образ.',
           white_btn('Снять свою вещь', 'AddSheet.dc.html') + text_link('Открыть Шкаф ›', 'WardrobeFirst.dc.html')),
    peek(MARK3, 'Что на тебе', '3 вещи из отмеченного'), nav('TodayNew.dc.html', badge=True)])
# 9 · утро 2-го дня
save('TodayDay2.dc.html', 'Сегодня: утро 2-го дня', [img(), SHADE, top(*D2),
    bottom('Сегодня', 'Дождь и +8: пальто сверху. Собрано из того, что ты отметила.', ask()),
    peek(MARK3 + [('miss',)], 'Что на тебе', 'из отмеченного · своих пока нет'), nav('TodayDay2.dc.html')])
# 9а · первая своя вещь
save('TodayFirstItem.dc.html', 'Сегодня: первая своя вещь', [img(), SHADE, top(*D2),
    bottom('Сегодня', 'Твои джинсы, а свитер и пальто из отмеченного. Под дождь.', ask()),
    peek([O(JE), M(SW), M(CO)], 'Что на тебе', '1 твоя · 2 из отмеченного'), nav('TodayFirstItem.dc.html')])
# 9б · главный экран
OWN3 = [O(CO), O(SW), O(JE), ('miss',)]
save('Today.dc.html', 'Сегодня', [img(), SHADE, top(*DW),
    bottom('Сегодня', 'Дождь и +6: пальто сверху, кроссовки оставь дома.', ask()),
    peek(OWN3, 'Что на тебе', '3 твои · не хватает обуви'), nav('Today.dc.html')])
# 9в · после «Нравится»
save('TodayLiked.dc.html', 'Сегодня: после «Нравится»', [img(cls=None), SHADE, top(*DW),
    bottom('Сегодня', 'Завтра подберу другой. Дождь и +6: пальто сверху.', liked_line()),
    peek(OWN3, 'Что на тебе', '3 твои · не хватает обуви'), nav('Today.dc.html')])
# 9д · примерка ещё готовится
status = lambda t: ('<p role="status" style="margin: 20px 0 0; display: flex; align-items: center; gap: 8px; font-size: 15px; line-height: 20px; font-weight: 600">'
                    f'<span class="ob-pulse" aria-hidden="true" style="width: 8px; height: 8px; border-radius: 4px; background: #f5c6a6"></span>{t}</p>')
save('TodayLoading.dc.html', 'Сегодня: ещё готовлю', [img(HER, None), SHADE, top(*D2),
    bottom('Сегодня', 'Пальто, свитер и джинсы. Примеряю на тебе.', status('Примеряю образ на сегодня')),
    peek([('sk',)] * 3, 'Что на тебе', 'собираю'), nav('TodayLoading.dc.html')])
# 9м · примеряю другое сочетание (после «Не очень»)
save('TodayRetry.dc.html', 'Сегодня: примеряю другое сочетание', [img(HER, None), SHADE, top(*DW),
    bottom('Сегодня', 'Платье, пальто и кеды. Примеряю на тебе.', status('Примеряю другое сочетание')),
    peek([M(DR), M(CO), M(SN)], 'Что будет на тебе', 'платье, пальто, кеды'), nav('TodayRetry.dc.html')])
# 9л · примерка не вышла: плоская раскладка, без чужого тела
flat = ('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 720px; background: #2b2529"></div>'
        '<div style="position: absolute; left: 45px; top: 120px; width: 300px; height: 330px; display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); grid-template-rows: repeat(2, minmax(0, 1fr)); gap: 8px">'
        f'<img src="{CO}" alt="Пальто" style="grid-row: 1 / 3; width: 100%; height: 100%; border-radius: 14px; object-fit: cover">'
        f'<img src="{SW}" alt="Свитер" style="width: 100%; height: 100%; border-radius: 14px; object-fit: cover">'
        f'<img src="{JE}" alt="Джинсы" style="width: 100%; height: 100%; border-radius: 14px; object-fit: cover"></div>')
save('TodayFlat.dc.html', 'Сегодня: без примерки', [flat, SHADE, top(*DW),
    bottom('Сегодня', 'Сегодня без примерки на тебе. Вот образ по вещам: пальто сверху, свитер под него.', ask()),
    peek(OWN3, 'Что в образе', '3 твои · не хватает обуви'), nav('TodayFlat.dc.html')])
# 9е · нет связи
off = '<span style="position: absolute; left: 24px; top: 110px; padding: 4px 12px 5px; border-radius: 999px; background: rgba(20,17,19,.65); font-size: 12px; line-height: 16px; font-weight: 600">Нет связи · показываю вчерашний образ</span>'
save('TodayOffline.dc.html', 'Сегодня: нет связи', [img(cls=None), SHADE, top('Четверг, 15 октября', 'Казань'), off,
    bottom('Вчерашний образ', 'Новый соберу, как только появится сеть.', glass_btn('Повторить', 'TodayDay2.dc.html', 20, 56)),
    peek(MARK3, 'Что на тебе', 'вчерашний образ'), nav('TodayOffline.dc.html')])
# 9ж · нет города
city_btn = ('<a href="CityPick.dc.html" style="margin-top: 12px; align-self: flex-start; display: flex; align-items: center; gap: 6px; height: 44px; padding: 0 16px; border-radius: 22px; background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 600">Указать город</a>')
save('TodayNoCity.dc.html', 'Сегодня: нет города', [img(), SHADE, top('Среда, 21 октября', 'Город не указан'),
    bottom('Сегодня', 'Пальто сверху, свитер под него. С погодой подберу точнее.', city_btn + ask()),
    peek(OWN3, 'Что на тебе', '3 твои · не хватает обуви'), nav('TodayNoCity.dc.html')])
# 9и · 9к · образ недели (видео один раз)
PAUSE = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff; stroke: none"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>'
PLAY = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff; stroke: none"><path d="M8 5.5v13l10-6.5Z"/></svg>'
slot = lambda icon, t: (f'<button type="button" aria-label="{t} видео" style="position: absolute; left: 24px; top: 104px; display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 16px 0 12px; border: 0; border-radius: 22px; background: rgba(20,17,19,.5); color: #ffffff; font: inherit; font-size: 14px; font-weight: 600; {TSH}">{icon}{t}</button>')
WREASON = 'Сухо и +4: пальто нараспашку, свитер и джинсы как на прогулку.'
save('TodayWeek.dc.html', 'Сегодня: образ недели', [img(cls='wk-play'), SHADE, top(*DS), slot(PAUSE, 'Пауза'),
    bottom('На выходные', WREASON, ask(like='TodayWeekLiked.dc.html', breath=False)),
    peek(OWN3[:3], 'Что на тебе', '3 твои вещи'), nav('TodayWeek.dc.html')])
share_btn = f'<a href="TodayWeekLiked.dc.html" style="margin-top: 8px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #fdf7f9; color: #272128; text-decoration: none; font-size: 17px; font-weight: 700">{SHARE.replace("currentColor", "#272128")}Поделиться видео</a>'
save('TodayWeekLiked.dc.html', 'Сегодня: образ недели, после «Нравится»', [img(cls=None), SHADE, top(*DS), slot(PLAY, 'Ещё раз'),
    bottom('На выходные', WREASON, liked_line('TodayWeek.dc.html') + share_btn),
    peek(OWN3[:3], 'Что на тебе', '3 твои вещи'), nav('TodayWeekLiked.dc.html')])

# день 1 по другим веткам и без фото: один каркас — розовая заливка 0–720, низ над 680
ROSE_FILL = '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 720px; background: #9b3a57"></div>'
col = lambda srcs: ('<div style="position: absolute; left: 0; right: 0; top: 120px; display: flex; flex-direction: column; align-items: center; gap: 8px">'
                    + ''.join(f'<img src="{s}" alt="" style="width: 132px; height: 92px; border-radius: 14px; object-fit: cover">' for s in srcs) + '</div>')
rose_top = lambda d: top(*d).replace('rgba(20,17,19,.35)', 'rgba(20,17,19,.2)')
ON = '#f4efe4'
save('TodayMeh.dc.html', 'Сегодня: день 1, после «Не очень»', [ROSE_FILL, col([DR, CO, SN]), rose_top(D1),
    bottom('Завтра соберу другой', 'Первый образ не зашёл, это нормально. Завтра утром здесь будет новый.',
           white_btn('Примерить другое сочетание', 'RevealMeh.dc.html', None) + glass_btn('Снять свою вещь', 'AddSheet.dc.html'), ON, ON),
    peek([M(DR), M(CO), M(SN)], 'Другое сочетание', 'платье, пальто, кеды', 'RevealMeh.dc.html'), nav('TodayMeh.dc.html')])
mood_img = f'<img src="{MOOD}" alt="" style="position: absolute; left: 95px; top: 112px; width: 200px; height: 300px; border-radius: 16px; object-fit: cover">'
save('TodaySorry.dc.html', 'Сегодня: день 1, после «Прости»', [ROSE_FILL, mood_img, rose_top(D1),
    bottom('Подскажи, что тебе близко', 'Соберу точнее. Завтра утром здесь будет новый образ.',
           white_btn('Собрать мудборд', 'Prisms.dc.html', None) + glass_btn('Снять свою вещь', 'AddSheet.dc.html'), ON, ON),
    peek(MARK3, 'Что ты отметила', '10 вещей из ленты', 'QuizSwipe.dc.html'), nav('TodaySorry.dc.html')])
save('TodayNoPhoto.dc.html', 'Сегодня: без фото', [ROSE_FILL, col([SW, JE, CO]), rose_top(D1),
    bottom('Образ собран. Не хватает тебя', 'Сфотографируешься, и завтра он будет на тебе.',
           white_btn('Сфотографироваться в полный рост', 'Photo.dc.html'), ON, ON),
    peek(MARK3, 'Что в образе', '3 вещи из отмеченного'), nav('TodayNoPhoto.dc.html')])
# 8г · без фото, 4-й день: образ вещами, зов свёрнут в строку
save('TodayNoPhotoLater.dc.html', 'Сегодня: без фото, 4-й день', [flat, SHADE, top('Суббота, 17 октября', 'Казань · +7°, облачно'),
    bottom('Сегодня', 'Облачно и +7: пальто сверху, свитер под него.', text_link('Образы на тебе появятся, когда будет фото ›', 'Photo.dc.html', 12)),
    peek(MARK3, 'Что в образе', 'из отмеченного'), nav('TodayNoPhotoLater.dc.html')])

# прокрутка, событие, «Не очень»: правки дат, целей и слов
for f in ('TodayScroll.dc.html', 'TodayEvent.dc.html', 'TodayNotQuite.dc.html'):
    s = open(P + f).read()
    s = s.replace('Вторник, 21 октября · +6°, дождь', 'Среда, 21 октября · Казань, +6°')
    s = s.replace('<a href="Today.dc.html" aria-label="Наверх, к образу" style="flex: none; display: block; width: 32px; height: 40px; border-radius: 8px; overflow: hidden"><img src="' + TRY + '" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 20%"></a>',
                  '<a href="Today.dc.html" aria-label="Наверх, к образу" style="flex: none; width: 44px; height: 44px; margin: 0 -6px; display: flex; align-items: center; justify-content: center"><img src="' + TRY + '" alt="" style="width: 32px; height: 40px; border-radius: 8px; object-fit: cover; object-position: 50% 20%"></a>')
    s = s.replace('height: 36px; padding: 0 14px; border: 0; border-radius: 999px;', 'height: 44px; padding: 0 16px; border: 0; border-radius: 999px;')
    s = s.replace('Субботний своп в Казани', 'Субботняя встреча в Казани')
    if f == 'TodayNotQuite.dc.html':
        s = s.replace('<a href="Today.dc.html" style="margin-top: 18px; height: 56px;', '<a href="TodayRetry.dc.html" style="margin-top: 18px; height: 56px;')
        if 'остальное завтра' not in s: s = s.replace('>Примерить это сочетание</a>', '>Примерить это сочетание</a>\n<p style="margin: 10px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: #6b5e64">Можно примерить ещё одно, остальное завтра</p>')
        assert 'TodayRetry' in s and 'остальное завтра' in s
    open(P + f, 'w').write(s)
print('ok')
