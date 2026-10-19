# Где живёт сохранённое из ленты магазинов: 4 варианта рядом (владелец 15.10 выбирает по картинке).
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
sys.argv = [sys.argv[0], sys.argv[1]]
src = open(os.path.join(here, 'build_shkaf.py')).read()
g = {'__name__': 'sk', 'sys': sys, '__file__': os.path.join(here, 'build_shkaf.py')}
exec(compile(src[:src.index("# 11 · наполненный шкаф")], 'sk', 'exec'), g)
P = g['P']
page, ic, UNB, ROOT, nav = g['page'], g['ic'], g['UNB'], g['ROOT'], g['nav']
shelf_head, ALL, chips, tile, grid, SNAP, need_row = g['shelf_head'], g['ALL'], g['chips'], g['tile'], g['grid'], g['SNAP'], g['need_row']
compose_tile, frame, flat_frame, LOOK_OWN = g['compose_tile'], g['frame'], g['flat_frame'], g['LOOK_OWN']
IMG = lambda n: 'img/' + n + '.jpg'
SHOP = [('ff-dress', 'FINN FLARE', '2 999 ₽', None), ('ekonika-loafers', 'ЭКОНИКА', '6 990 ₽', 'Дешевле на 500 ₽'), ('sela-polo', 'SELA', '3 799 ₽', None),
        ('cultt-bag', 'THE CULTT', '130 000 ₽', None), ('ostin-dress', "O'STIN", '2 999 ₽', None), ('sela-top', 'SELA', '1 299 ₽', None),
        ('ostin-jeans', "O'STIN", '1 999 ₽', None), ('cultt-gucci', 'THE CULTT', '90 000 ₽', None), ('sm-vest', 'СПОРТМАСТЕР', '6 999 ₽', None)]
SQUARE = {'ekonika-loafers'}

def head(sub, right=''):
    return (f'<div style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 8px">'
            f'<div style="display: flex; flex-direction: column; gap: 2px"><h1 style="margin: 0; {UNB}; font-size: 26px; line-height: 30px">Шкаф</h1>'
            f'<span style="font-size: 14px; line-height: 20px; color: #6b5e64">{sub}</span></div>{right}</div>')
def shop_card(n, brand, price, drop, w=104, h=138, sold=False):
    fit = 'contain' if n in SQUARE else 'cover'
    pr = (f'<span style="font-size: 13px; line-height: 17px; color: #6b5e64">Раскупили</span>' if sold else
          f'<b style="font-size: 13px; line-height: 17px; font-weight: 600">{price}</b>'
          + (f'<span style="font-size: 11px; line-height: 15px; font-weight: 600; color: #a8425f; white-space: nowrap">{drop}</span>' if drop else ''))
    return (f'<a href="FeedSavedList.dc.html" style="flex: none; display: flex; flex-direction: column; gap: 2px; width: {w}px; text-decoration: none; color: #272128">'
            f'<span style="display: block; width: {w}px; height: {h}px; border-radius: 12px; overflow: hidden; background: #fdf7f9"><img src="{IMG(n)}" alt="" style="width: 100%; height: 100%; object-fit: {fit}; object-position: 50% 0{"; filter: grayscale(1); opacity: .55" if sold else ""}"></span>'
            f'<span style="margin-top: 4px; font-size: 11px; line-height: 14px; font-weight: 700; letter-spacing: .04em; color: #6b5e64; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{brand}</span>{pr}</a>')
LOOKS = ('<div style="display: flex; gap: 12px; margin: 10px -24px 0 0; overflow: hidden">' + compose_tile()
         + frame(156, 208, '50% 18%', 'Сегодня', None, LOOK_OWN, '')
         + flat_frame(156, 208, 'party', None, '14 окт', 'На выпускной', 'LookCardShop.dc.html', True) + '</div>')
OWN_ITEMS = [shelf_head('Вещи', '<span style="font-size: 14px; color: #6b5e64">12</span>'),
             chips(['Все 12', 'Верх 4', 'Низ 3', 'Платья 1', 'Верхняя одежда 2', 'Обувь 1']),
             grid([tile(k) for k in ('sweater', 'jeans', 'coat', 'dress', 'sneakers')] + [SNAP])]
_NEW = []
def save(name, title, parts, root=ROOT, navhtml=None, wrap=True):
    body = '\n'.join(parts)
    if wrap: body = '<div style="flex: none; display: flex; flex-direction: column">\n' + body + '\n</div>'
    open(P + name + '.dc.html', 'w').write(page(title, body + '\n' + (nav() if navhtml is None else navhtml), root=root))
    _NEW.append(name)

# А · полка «Нравится в магазинах» в самом низу Шкафа (ux). Экран прокручен вниз — видно конец сетки и полку.
shelf = (shelf_head('Нравится в магазинах', '<a href="FeedSavedList.dc.html" style="display: flex; align-items: center; min-height: 44px; margin: -12px 0; font-size: 14px; font-weight: 600; text-decoration: none">Все 50 ›</a>')
         + '<div style="display: flex; gap: 10px; margin: 10px -24px 0 0; overflow: hidden">' + ''.join(shop_card(*s) for s in SHOP[:5]) + '</div>')
scrolled = ('<div style="display: flex; align-items: center; justify-content: center; height: 24px; margin-top: 6px; font-size: 12px; color: #6b5e64">прокручено вниз</div>'
            + grid([tile(k) for k in ('coat', 'dress', 'sneakers')] + [SNAP], mt=6))
save('SavedVarA', 'Сохранённое: полка внизу Шкафа', [scrolled, shelf])

# Б · строка-вход «Нравится в магазинах · 50» под полкой образов (product)
def minis3():
    return ''.join(f'<span style="flex: none; width: 30px; height: 40px; margin-left: {0 if i == 0 else -10}px; border-radius: 7px; overflow: hidden; box-shadow: 0 0 0 2px #fdf7f9; background: #fdf7f9"><img src="{IMG(n)}" alt="" style="width: 100%; height: 100%; object-fit: {"contain" if n in SQUARE else "cover"}; object-position: 50% 0"></span>'
                   for i, n in enumerate(('ff-dress', 'ekonika-loafers', 'sela-polo')))
entry = ('<a href="FeedSavedList.dc.html" style="display: flex; align-items: center; gap: 12px; margin-top: 14px; min-height: 60px; box-sizing: border-box; padding: 8px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">'
         f'<span style="flex: none; display: flex">{minis3()}</span>'
         '<span style="flex: 1; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">Нравится в магазинах · 50</b><span style="font-size: 13px; line-height: 18px; color: #a8425f; font-weight: 600">2 подешевели</span></span>'
         + ic('chev', 18, '#6b5e64', 2) + '</a>')
save('SavedVarB', 'Сохранённое: строка-вход в Шкафу', [head('4 образа · 12 вещей'), shelf_head('Образы', ALL), LOOKS, entry] + OWN_ITEMS)

# В · вход в «Магазинах»: подписанная плашка рядом с лупой (не голое сердце, его не поняли)
feed = open(P + 'Feed.dc.html').read()
m = re.search(r'<a href="FeedSearch\.dc\.html" aria-label="Поиск".*?</a>', feed, re.S)
assert m, 'лупа ленты'
pill = ('<a href="FeedSavedList.dc.html" aria-label="Сохранённое: 12" style="flex: none; display: flex; align-items: center; gap: 6px; height: 36px; padding: 0 12px; border-radius: 18px; '
        'backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); background: rgba(20,17,19,.24); color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 700; text-shadow: 0 1px 6px rgba(0,0,0,.45)">'
        + ic('heart', 18, '#ffffff', 2.1) + 'Сохранённое 12</a>')
var_c = feed.replace(m.group(0), '<div style="flex: none; display: flex; align-items: center; gap: 4px">' + pill + m.group(0) + '</div>', 1)
var_c = re.sub(r'<title>.*?</title>', '<title>Сохранённое: вход в Магазинах</title>', var_c, count=1)
open(P + 'SavedVarC.dc.html', 'w').write(var_c); _NEW.append('SavedVarC')

# Г · переключатель в заголовке «Вещи»: «Мои 12 · Из магазинов 50» (impeccable). Полка образов общая.
def switch(sel):
    def w(t, n, on, href):
        st = 'color: #272128; font-weight: 700' if on else 'color: #6b5e64; font-weight: 600'
        return (f'<a href="{href}" role="tab" aria-selected="{"true" if on else "false"}" style="display: flex; align-items: baseline; gap: 5px; min-height: 44px; align-items: center; text-decoration: none; {st}; font-size: 18px; line-height: 23px">'
                f'{t}<span style="font-size: 14px; font-weight: 500; color: #6b5e64">{n}</span></a>')
    return ('<div role="tablist" style="display: flex; align-items: center; gap: 18px; margin: 6px 0 -10px">'
            + w('Мои', '12', sel == 0, 'SavedVarD.dc.html') + w('Из магазинов', '50', sel == 1, 'SavedVarD2.dc.html') + '</div>')
save('SavedVarD', 'Сохранённое: Шкаф, «Мои»', [head('4 образа · 12 вещей'), shelf_head('Образы', ALL), LOOKS, switch(0),
     chips(['Все 12', 'Верх 4', 'Низ 3', 'Платья 1', 'Верхняя одежда 2', 'Обувь 1']),
     grid([tile(k) for k in ('sweater', 'jeans', 'coat', 'dress', 'sneakers')] + [SNAP])])
shop_grid = ('<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 8px; margin-top: 10px">'
             + ''.join(shop_card(*s, w=106, h=140) for s in SHOP[:6]) + '</div>'
             '<a href="FeedSavedList.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: 14px; min-height: 48px; border-top: 1px solid #e6d6dc; text-decoration: none; color: #6b5e64; font-size: 15px; font-weight: 600">Раскупили · 2' + ic('chev', 18, '#6b5e64', 2) + '</a>')
save('SavedVarD2', 'Сохранённое: Шкаф, «Из магазинов»', [head('4 образа · 12 вещей'), shelf_head('Образы', ALL), LOOKS, switch(1),
     chips(['Все 50', 'Верх 18', 'Низ 9', 'Платья 11', 'Обувь 7', 'Сумки 5']), shop_grid])

# ---- доска вариантов под деревом ленты
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, W, H, PC = f4['doc'], f4['card'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Плюс', b), ('Минус', c)]
ROW = [('SavedVarA', 'А · Полка внизу Шкафа', S('В самом низу Шкафа, под своими вещами, полка «Нравится в магазинах»: последние вещи с ценой и «Все 50 ›» (список 13з).', 'Магазинное рядом, когда собираешь образ; своё всегда выше.', 'При 30 своих вещах полка уезжает далеко вниз, её не найдут.')),
       ('SavedVarB', 'Б · Строка-вход под образами', S('Под полкой образов одна строка: три миниатюры, «Нравится в магазинах · 50», «2 подешевели» → список 13з.', 'Шкаф остаётся про своё; вход всегда на виду, видно «подешевело».', 'Сами вещи на шаг дальше; список — отдельный экран.')),
       ('SavedVarC', 'В · Вход в «Магазинах»', S('В ленте рядом с лупой подписанная плашка «♥ Сохранённое 12» → список 13з.', 'Сохранённое там же, где его ставят; Шкаф не меняется.', 'Из Шкафа не видно, хотя образы собирают там.')),
       ('SavedVarD', 'Г · «Мои · Из магазинов» в Шкафу', S('Заголовок «Вещи» стал переключателем «Мои 12 · Из магазинов 50»; полка образов общая. Открыто «Мои».', 'Своё по умолчанию; магазинное в одном тапе и видно числом; отдельный список не нужен.', 'Ещё один переключатель на экране (но на месте заголовка, без новой полосы).')),
       ('SavedVarD2', 'Г · открыто «Из магазинов»', S('Те же чипы категорий, но по магазинным; плитки с ценой, «Дешевле на 500 ₽», внизу «Раскупили · 2».', 'Сохранённое как часть Шкафа: категории, цена, наличие в одном месте.', 'Данные — избранное магазинов, не вещи Шкафа: «В шкаф» и «Нравится» надо объяснить.'))]
c = json.load(open(P + 'canvas.json')); b = c['boards']
ff = b['FlowFeed.dc.html']
FX, FY = -120, ff['y'] + ff['h'] + 520
VW = (len(ROW) - 1) * PC + W + 300 + 24 + 240
VH = 300 + H + 140
lx = lambda col: col * PC - FX
parts = [f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 3200px; font-size: 19px; line-height: 26px; color: #b9a6ae">Где живёт сохранённое из ленты магазинов. Хранится отдельно от Шкафа (гейты: лайков на порядок больше, вещь в Шкафу стоит денег, пуши о цене держатся на сохранённом). А, Б, В ведут на один и тот же список (13з), в Г он стал половиной Шкафа. Выбери вариант, доску уберу.</div>']
for col, (scr, title, cp) in enumerate(ROW):
    key = scr + '.dc.html'
    e = b.get(key, {}); e.update(x=col * PC, y=FY + 300, w=W, h=H, title=title, is_interactive=True); b[key] = e
    if key not in c['order']: c['order'].append(key)
    parts.append(card(lx(col) + W + 24, 316, title.split(' · ', 1)[-1], cp))
open(P + 'FlowSavedVar.dc.html', 'w').write(doc('Где живёт сохранённое', VW, VH, '#1f1b1e', '\n'.join(parts)))
b['FlowSavedVar.dc.html'] = {'x': FX, 'y': FY, 'w': VW, 'h': VH, 'title': 'Где живёт сохранённое — варианты'}
o = [x for x in c['order'] if x != 'FlowSavedVar.dc.html']
o.insert(o.index('SavedVarA.dc.html'), 'FlowSavedVar.dc.html'); c['order'] = o
c['notes']['saved_var'] = {'x': 0, 'y': FY - 260, 'text': 'Где живёт сохранённое (4 варианта)', 'kind': 'title1', 'maxW': VW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('board at', FX, FY, VW, VH, _NEW)
