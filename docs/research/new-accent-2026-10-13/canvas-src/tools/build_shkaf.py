# Шкаф 2.0 (раскладка 1В): дерево состояний, пэкшоты, без «Надела», «Собрать свой» в нынешний конструктор.
import sys, os, json
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_wvar.py')).read()
g = {'__name__': 'wv', 'sys': sys, '__file__': os.path.join(here, 'build_wvar.py')}
sys.argv = [sys.argv[0], sys.argv[1]]
exec(compile(src[:src.index("SUB = '4 образа · 12 вещей'")], 'wv', 'exec'), g)
P = g['P']; page, ic, UNB, SHADOW, ROOT, nav, header = g['page'], g['ic'], g['UNB'], g['SHADOW'], g['ROOT'], g['nav'], g['header']
TRY, SW, JE, CO = g['TRY'], g['SW'], g['JE'], g['CO']
B = lambda h: '/_blob/' + h
K = {'sweater': B('aec13ef396dd34d8dacf9bbb2f28c982'), 'jeans': B('70617f69710708fa7db9cfaf55894d94'), 'coat': B('2a043e6b49fab4b10f417e41ad4ea673'),
     'dress': B('7ed8c8bda5cf498641c2313ff3c81eb4'), 'sneakers': B('1e104e1494ce2853a20adb6dba7f4ca0'), 'bag': B('b8eca116733794bf6f1fa60e38149503')}
NAMES = {'sweater': 'Свитер оверсайз', 'jeans': 'Прямые джинсы', 'coat': 'Пальто с поясом', 'dress': 'Платье миди', 'sneakers': 'Кроссовки', 'bag': 'Сумка-портфель'}

def pack(key, w='100%', h=136, pad=10, bg='#fdf7f9', radius=12, extra=''):
    return (f'<span style="display: flex; align-items: center; justify-content: center; width: {w if isinstance(w, str) else str(w) + "px"}; height: {h}px; box-sizing: border-box; padding: {pad}px; background: {bg}; border-radius: {radius}px; {extra}">'
            f'<img src="{K[key]}" alt="{NAMES[key]}" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>')
def mini(key, own=True, w=28, h=36):
    ring = 'box-shadow: 0 0 0 1.5px #272128; ' if own else ''
    return f'<span style="flex: none; display: flex; align-items: center; justify-content: center; width: {w}px; height: {h}px; padding: 2px; box-sizing: border-box; background: #fdf7f9; border-radius: 6px; {ring}"><img src="{K[key]}" alt="" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
MISS = lambda w=28, h=36: f'<span style="flex: none; width: {w}px; height: {h}px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 6px"></span>'
def frame(w, h, pos, tag=None, date=None, items=(), caption='', href='LookCard.dc.html', shop=False):
    t = f'<span style="position: absolute; left: 8px; top: 8px; padding: 2px 8px 3px; border-radius: 999px; background: rgba(20,17,19,.5); color: #ffffff; font-size: 12px; line-height: 16px; font-weight: 600">{tag}</span>' if tag else ''
    d = f'<span style="position: absolute; left: 10px; bottom: 8px; color: #ffffff; font-size: 12px; line-height: 16px; font-weight: 600; text-shadow: 0 1px 6px rgba(0,0,0,.5)">{date}</span>' if date else ''
    strip = ''
    cap = f'<span style="margin-top: 6px; font-size: 13px; line-height: 18px; font-weight: 600; color: #272128">{caption}</span>' if caption else ''
    return (f'<a href="{href}" style="flex: none; display: flex; flex-direction: column; width: {w}px; text-decoration: none; color: #272128">'
            f'<span style="position: relative; display: block; width: {w}px; height: {h}px; border-radius: 20px; overflow: hidden; background: #141113"><img src="{TRY}" alt="Образ" style="width: 100%; height: 100%; object-fit: cover; object-position: {pos}">{t}{d}{('<span aria-label="Есть вещи из магазина" style="position: absolute; right: 8px; bottom: 8px; z-index: 6; width: 28px; height: 28px; border-radius: 14px; background: rgba(253,247,249,.94); display: flex; align-items: center; justify-content: center"><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #9b3a57; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M5 8h14l-1.1 12H6.1L5 8Z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/></svg></span>') if shop else ""}</span>{strip}{cap}</a>')

FLAT_LAYOUTS = {
    'party': [('coat', .02, .10, .50, -3, 1), ('dress', .26, .04, .52, -2, 3), ('sneakers', .58, .70, .36, -10, 4)],
    'casual': [('sweater', .16, .04, .64, -4, 3), ('jeans', .22, .40, .58, 2.5, 2), ('sneakers', .58, .72, .34, -10, 4)],
    'few': [('jeans', .20, .14, .58, 2.5, 2), ('sneakers', .50, .66, .40, -10, 4)],
    'bag': [('sweater', .16, .04, .64, -4, 3), ('jeans', .22, .40, .58, 2.5, 2), ('bag', .06, .70, .30, 12, 4)],
}
def flat_frame(w, h, layout, tag=None, date=None, caption='', href='LookCard.dc.html', shop=False):
    imgs = ''.join(f'<img src="{K[k]}" alt="" style="position: absolute; left: {round(x*w)}px; top: {round(y*h)}px; width: {round(ww*w)}px; object-fit: contain; transform: rotate({r}deg); z-index: {z}; filter: drop-shadow(0 4px 6px rgba(44,42,38,.16))">'
                   for k, x, y, ww, r, z in FLAT_LAYOUTS[layout])
    t = f'<span style="position: absolute; left: 8px; top: 8px; z-index: 5; padding: 2px 8px 3px; border-radius: 999px; background: rgba(20,17,19,.5); color: #ffffff; font-size: 12px; line-height: 16px; font-weight: 600">{tag}</span>' if tag else ''
    d = f'<span style="position: absolute; left: 10px; bottom: 8px; z-index: 5; color: #6b5e64; font-size: 12px; line-height: 16px; font-weight: 600">{date}</span>' if date else ''
    cap = f'<span style="margin-top: 6px; font-size: 13px; line-height: 18px; font-weight: 600; color: #272128">{caption}</span>' if caption else ''
    return (f'<a href="{href}" style="flex: none; display: flex; flex-direction: column; width: {w}px; text-decoration: none; color: #272128">'
            f'<span aria-label="Образ раскладкой" style="position: relative; display: block; width: {w}px; height: {h}px; box-sizing: border-box; border: 1px solid #e6d6dc; border-radius: 20px; overflow: hidden; background: #fdf7f9">{imgs}{t}{d}{('<span aria-label="Есть вещи из магазина" style="position: absolute; right: 8px; bottom: 8px; z-index: 6; width: 28px; height: 28px; border-radius: 14px; background: rgba(253,247,249,.94); display: flex; align-items: center; justify-content: center"><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #9b3a57; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M5 8h14l-1.1 12H6.1L5 8Z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/></svg></span>') if shop else ""}</span>{cap}</a>')
LOOK_OWN = []
def compose_tile(w=156, h=208, href='Composer.dc.html'):
    return (f'<a href="{href}" aria-label="Собрать свой образ: нынешний конструктор" style="flex: none; width: {w}px; height: {h}px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 20px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; text-decoration: none; color: #272128">'
            '<span style="width: 44px; height: 44px; border-radius: 22px; background: #232323; display: flex; align-items: center; justify-content: center"><svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 2.4; stroke-linecap: round"><path d="M12 5v14M5 12h14"/></svg></span>'
            '<span style="font-size: 15px; line-height: 20px; font-weight: 700; text-align: center">Собрать<br>свой образ</span></a>')
def shelf_head(title, right=''):
    return f'<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 16px"><b style="font-size: 18px; line-height: 23px">{title}</b>{right}</div>'
ALL = '<a href="AllLooks.dc.html" style="display: flex; align-items: center; min-height: 44px; margin: -12px 0; font-size: 14px; font-weight: 600; text-decoration: none">Все 4 ›</a>'
def chips(items, sel=0):
    out = []
    for i, t in enumerate(items):
        on = i == sel
        st = 'background: #272128; color: #fdf7f9' if on else 'background: #ece0e5; color: #272128'
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" style="flex: none; height: 44px; padding: 0 14px; border: 0; border-radius: 999px; {st}; font: inherit; font-size: 14px; font-weight: 600">{t}</button>')
    return '<div role="group" aria-label="Категории" style="display: flex; gap: 6px; margin: 10px -24px 0 0; overflow: hidden">' + ''.join(out) + '</div>'
def tile(key):
    return f'<a href="ItemCard.dc.html" style="display: block; text-decoration: none">{pack(key)}</a>'
SNAP = g['SNAP']
def grid(tiles, mt=10):
    return f'<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: {mt}px">' + ''.join(tiles) + '</div>'
def save(name, title, parts, root=ROOT, with_nav=True, wrap=False):
    # wrap: содержимое длиннее экрана — не даём колонке сжимать блоки, лишнее уходит под нижний край (как при прокрутке)
    body = '\n'.join(parts)
    if wrap:
        body = '<div style="flex: none; display: flex; flex-direction: column">\n' + body + '\n</div>'
    open(P + name + '.dc.html', 'w').write(page(title, body + ('\n' + nav() if with_nav else ''), root=root))

import os as _os
_INTENDED = {'Wardrobe', 'WardrobeFirst'}
_orig_save = save
def save(name, *a, **k):
    if name not in _INTENDED and _os.path.exists(P + name + '.dc.html') and name not in _NEW:
        raise SystemExit('name collision: ' + name)
    return _orig_save(name, *a, **k)
_NEW = {'ShopItemCard', 'ShopItemInWardrobe', 'ShopItemDrop', 'ShopItemSold', 'WardrobeShop', 'LookCardShop', 'ComposerEmpty', 'Composer', 'ComposerTryOn', 'ComposerResult', 'WardrobeRef', 'WardrobeFew', 'AllLooks', 'LookCard', 'ItemCard'}


WANT = lambda key: f'<span style="flex: none; display: flex; align-items: center; justify-content: center; width: 32px; height: 40px; padding: 3px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 6px; background: #fdf7f9"><img src="{K[key]}" alt="" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
need_row = ('<a href="FeedQuery.dc.html" style="display: flex; align-items: center; gap: 12px; margin-top: 14px; min-height: 64px; box-sizing: border-box; padding: 10px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">'
            '<span style="flex: none; display: flex; gap: 4px">' + mini('coat', True, 32, 40) + WANT('bag') + '</span>'
            '<span style="flex: 1; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">К пальто не хватает сумки</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Подобрали в магазинах Казани</span></span>' + ic('chev', 18, '#6b5e64', 2) + '</a>')

# Вещи: «Мои · Из магазинов» на месте заголовка (владелец 15.10, вариант Г). Сохранённое из ленты — вторая половина.
def switch(mine, shop, sel=0, mine_href='Wardrobe.dc.html'):
    def w(t, n, on, href):
        st = 'color: #272128; font-weight: 700' if on else 'color: #6b5e64; font-weight: 600'
        return (f'<a href="{href}" role="tab" aria-selected="{"true" if on else "false"}" style="display: flex; align-items: center; gap: 5px; min-height: 44px; text-decoration: none; {st}; font-size: 18px; line-height: 23px">'
                f'{t}<span style="font-size: 14px; font-weight: 500; color: #6b5e64">{n}</span></a>')
    return ('<div role="tablist" aria-label="Вещи" style="display: flex; align-items: center; gap: 18px; margin: 6px 0 -10px">'
            + w('Мои', mine, sel == 0, mine_href) + w('Из магазинов', shop, sel == 1, 'WardrobeShop.dc.html') + '</div>')
IMG = lambda n: 'img/' + n + '.jpg'
SQUARE = {'ekonika-loafers'}
def shop_card(n, brand, price, drop=None, w=106, h=140):
    fit = 'contain' if n in SQUARE else 'cover'
    dr = f'<span style="font-size: 12px; line-height: 16px; font-weight: 600; color: #a8425f; white-space: nowrap">{drop}</span>' if drop else ''
    href = 'ShopItemDrop.dc.html' if drop else 'ShopItemCard.dc.html'
    return (f'<a href="{href}" style="display: flex; flex-direction: column; gap: 2px; text-decoration: none; color: #272128">'
            f'<span style="display: block; width: 100%; height: {h}px; border-radius: 12px; overflow: hidden; background: #fdf7f9"><img src="{IMG(n)}" alt="" style="width: 100%; height: 100%; object-fit: {fit}; object-position: 50% 0"></span>'
            f'<span style="margin-top: 4px; font-size: 11px; line-height: 14px; font-weight: 700; letter-spacing: .04em; color: #6b5e64; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{brand}</span>'
            f'<b style="font-size: 13px; line-height: 17px; font-weight: 600">{price}</b>{dr}</a>')

# 11 · наполненный шкаф (раскладка 1В): полка образов + вещи пэкшотами с категориями
save('Wardrobe', 'Шкаф', [header('4 образа · 12 вещей', collect=False),
    shelf_head('Образы', ALL),
    '<div style="display: flex; gap: 12px; margin: 10px -24px 0 0; overflow: hidden">' + compose_tile()
    + frame(156, 208, '50% 18%', 'Сегодня', None, LOOK_OWN, '')
    + flat_frame(156, 208, 'party', None, '14 окт', 'На выпускной', 'LookCardShop.dc.html', True) + '</div>',
    need_row,
    switch('12', '50'),
    chips(['Все 12', 'Верх 4', 'Низ 3', 'Платья 1', 'Верхняя одежда 2', 'Обувь 1']),
    grid([tile(k) for k in ('sweater', 'jeans', 'coat', 'dress', 'sneakers')] + [SNAP])], wrap=True)

# 11о · «Из магазинов»: сохранённое из ленты магазинов и положенное «В шкаф» (избранное, не вещи Шкафа)
SHOPS = [('ff-dress', 'FINN FLARE', '2 999 ₽', None), ('ekonika-loafers', 'ЭКОНИКА', '6 990 ₽', 'Дешевле на 500 ₽'), ('sela-polo', 'SELA', '3 799 ₽', None),
         ('cultt-bag', 'THE CULTT', '130 000 ₽', None), ('ostin-dress', "O'STIN", '2 999 ₽', None), ('sela-top', 'SELA', '1 299 ₽', None)]
save('WardrobeShop', 'Шкаф: из магазинов', [header('4 образа · 12 вещей', collect=False),
    shelf_head('Образы', ALL),
    '<div style="display: flex; gap: 12px; margin: 10px -24px 0 0; overflow: hidden">' + compose_tile()
    + frame(156, 208, '50% 18%', 'Сегодня', None, LOOK_OWN, '')
    + flat_frame(156, 208, 'party', None, '14 окт', 'На выпускной', 'LookCardShop.dc.html', True) + '</div>',
    switch('12', '50', sel=1),
    chips(['Все 50', 'Верх 18', 'Низ 9', 'Платья 11', 'Обувь 7', 'Сумки 5']),
    '<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 8px; margin-top: 10px">' + ''.join(shop_card(*x) for x in SHOPS) + '</div>',
    '<a href="ShopItemSold.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: 14px; min-height: 48px; border-top: 1px solid #e6d6dc; text-decoration: none; color: #6b5e64; font-size: 15px; font-weight: 600">Раскупили · 2' + ic('chev', 18, '#6b5e64', 2) + '</a>'], wrap=True)

# 11п–11р · карточка магазинной вещи в Шкафу (тап в «Из магазинов»). Основа — гейты 15.10 по сохранённому:
# подешевела — без зачёркивания; раскупили — «Похожие» («Купила» снято 15.10); подешевела — без зачёркивания; раскупили — «Похожие».
CHEV = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: #6b5e64; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M9 6l6 6-6 6"/></svg>'
HEART_ON = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: #a8425f"><path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"/></svg>'
OUT = '<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round"><path d="M7 17 17 7M9 7h8v8"/></svg>'
CHECK = lambda c='#9b3a57': f'<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>'
HANGER = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M9.8 7a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 17.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 10.5"/></svg>'
SROOT = ROOT.replace('padding: 54px 24px 84px', 'padding: 54px 24px 34px')
def sbar():
    return ('<div style="display: flex; align-items: center; justify-content: space-between; margin: 4px -12px 0">'
            '<a href="WardrobeShop.dc.html" aria-label="Назад" style="width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #272128"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg></a>'
            f'<button type="button" aria-label="В сохранённом: убрать" aria-pressed="true" style="width: 44px; height: 44px; border: 0; background: transparent; display: flex; align-items: center; justify-content: center">{HEART_ON}</button></div>')
def sphoto(n, sold=False, photos=4):
    # кадр 3:4 (342×456, гейты 15.10: не резать подол), чёрточки внизу как PhotoDashes экрана товара; tone light на белом пэкшоте
    fit = 'contain' if n in SQUARE else 'cover'
    f = '; filter: grayscale(1); opacity: .55' if sold else ''
    light = n in SQUARE
    on, off = ('rgba(39,33,40,.85)', 'rgba(39,33,40,.25)') if light else ('rgba(255,255,255,.95)', 'rgba(255,255,255,.38)')
    dashes = ''.join(f'<span style="width: 16px; height: 3px; border-radius: 2px; background: {on if i == 0 else off}"></span>' for i in range(photos)) if photos > 1 else ''
    return (f'<div style="position: relative; flex: none; margin-top: 4px; height: 456px; border-radius: 20px; overflow: hidden; background: #fdf7f9">'
            f'<img src="{IMG(n)}" alt="" style="width: 100%; height: 100%; object-fit: {fit}; object-position: 50% 0{f}">'
            f'<div aria-label="Фото 1 из {photos}" style="position: absolute; left: 0; right: 0; bottom: 12px; display: flex; justify-content: center; gap: 5px">{dashes}</div></div>')
def sinfo(brand, title, price, drop=None, size='Твой размер M есть', sold=False):
    pr = ('<span style="font-size: 16px; line-height: 22px; color: #6b5e64">Нет в наличии</span>' if sold else
          f'<span style="{UNB}; font-size: 22px; line-height: 28px">{price}</span>' + (f'<span style="font-size: 13px; line-height: 18px; font-weight: 600; color: #a8425f">{drop}</span>' if drop else ''))
    sz = '' if sold else (f'<div style="display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-top: 2px; min-height: 44px; font-size: 14px; line-height: 20px">'
                          f'<span style="display: flex; align-items: center; gap: 6px">{CHECK()}{size}</span>'
                          '<a href="FeedSimilar.dc.html" style="display: flex; align-items: center; min-height: 44px; padding-left: 12px; font-size: 14px; font-weight: 600; color: #9b3a57; text-decoration: none">Похожие ›</a></div>')
    return (f'<span style="margin-top: 14px; font-size: 12px; line-height: 16px; font-weight: 700; letter-spacing: .06em; color: #6b5e64">{brand}</span>'
            f'<b style="margin-top: 2px; font-size: 20px; line-height: 25px; font-weight: 600">{title}</b>'
            f'<div style="display: flex; align-items: baseline; flex-wrap: wrap; column-gap: 10px; margin-top: 8px">{pr}</div>{sz}')
BTN = 'height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600'
def sbuttons(inw=False, sold=False):
    if sold:
        return f'<a href="FeedSimilar.dc.html" style="margin-top: 16px; {BTN}; background: #232323; color: #ffffff">Похожие в магазинах</a>'
    second = (f'<span style="{BTN}; gap: 6px; background: #ece0e5; color: #272128; font-size: 15px">{CHECK("#272128")}В Шкафу</span>' if inw else
              f'<a href="ShopItemInWardrobe.dc.html" style="{BTN}; gap: 6px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; font-size: 15px">{HANGER}В шкаф</a>')
    return ('<div style="display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 8px; margin-top: 12px">'
            f'<a href="FeedGo.dc.html" style="{BTN}; background: #232323; color: #ffffff">В магазин{OUT}</a>{second}</div>')
# «В образах»: те же кадры, что на полке Шкафа, без контейнера; «Собрать ещё» пунктиром, как «Собрать свой образ»
def look_tile(extra):
    imgs = (f'<img src="{IMG("ff-dress")}" alt="" style="position: absolute; left: 8px; top: 10px; width: 46px; height: 108px; border-radius: 8px; object-fit: cover; object-position: 50% 0">'
            + ''.join(f'<img src="{K[k]}" alt="" style="position: absolute; left: {x}px; top: {y}px; width: {w}px; object-fit: contain; filter: drop-shadow(0 3px 4px rgba(44,42,38,.14))">' for k, x, y, w in extra))
    return f'<a href="LookCardShop.dc.html" style="position: relative; flex: none; width: 96px; height: 128px; box-sizing: border-box; border: 1px solid #e6d6dc; border-radius: 16px; background: #fdf7f9; overflow: hidden">{imgs}</a>'
in_looks = ('<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 18px"><b style="font-size: 16px; line-height: 21px">В образах · 2</b></div>'
            '<div style="display: flex; gap: 10px; margin-top: 10px">' + look_tile([('coat', 52, 8, 38), ('sneakers', 54, 84, 34)]) + look_tile([('sweater', 52, 8, 40), ('bag', 56, 80, 32)])
            + '<a href="Composer.dc.html" style="flex: none; width: 96px; height: 128px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 16px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; text-align: center; font-size: 13px; line-height: 17px; font-weight: 600; text-decoration: none; color: #272128">'
            '<span style="width: 32px; height: 32px; border-radius: 16px; background: #232323; display: flex; align-items: center; justify-content: center"><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 2.4; stroke-linecap: round"><path d="M12 5v14M5 12h14"/></svg></span>Собрать<br>ещё</a></div>')
# убрать из сохранённого — только сердцем сверху (как в ленте); нижней ссылки нет
save('ShopItemCard', 'Шкаф: вещь из магазина', [sbar(), sphoto('ff-dress'), sinfo('FINN FLARE', 'Платье миди А-силуэта', '2 999 ₽'), sbuttons()], root=SROOT, with_nav=False, wrap=True)
save('ShopItemInWardrobe', 'Шкаф: вещь из магазина в Шкафу', ['<div style="flex: none; display: flex; flex-direction: column; margin-top: -250px">' + '\n'.join([sbar(), sphoto('ff-dress'), sinfo('FINN FLARE', 'Платье миди А-силуэта', '2 999 ₽'), sbuttons(inw=True), in_looks]) + '</div>'], root=SROOT, with_nav=False, wrap=True)
save('ShopItemDrop', 'Шкаф: вещь подешевела', [sbar(), sphoto('ekonika-loafers', photos=5), sinfo('ЭКОНИКА', 'Демисезонные лоферы', '6 490 ₽', 'на 500 ₽ дешевле, чем при сохранении', 'Твой размер 38 есть'), sbuttons()], root=SROOT, with_nav=False, wrap=True)
save('ShopItemSold', 'Шкаф: вещь раскупили', [sbar(), sphoto('sela-polo', sold=True, photos=3), sinfo('SELA', 'Вязаный джемпер-поло из шерсти', '', sold=True), sbuttons(sold=True)], root=SROOT, with_nav=False, wrap=True)
for _k in ('ShopItemBought.dc.html',):   # «Купила» снято владельцем 15.10
    if os.path.exists(P + _k): os.remove(P + _k)

# 11б · одна-две свои вещи: лесенка без упрёка
ladder = ('<div style="display: flex; align-items: center; gap: 12px; margin-top: 12px; min-height: 64px; box-sizing: border-box; padding: 10px 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px">'
          '<span style="flex: none; display: flex; gap: 4px">' + mini('jeans', True, 32, 40) + mini('sneakers', True, 32, 40) + MISS(32, 40) + '</span>'
          '<span style="flex: 1; display: flex; flex-direction: column; gap: 1px"><b style="font-size: 15px; line-height: 20px">Ещё одна вещь, и образ будет весь твой</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Не хватает верха</span></span></div>')
save('WardrobeFew', 'Шкаф: две свои вещи', [header('2 образа · 2 вещи', collect=False),
    shelf_head('Образы'),
    '<div style="display: flex; gap: 12px; margin: 10px -24px 0 0; overflow: hidden">'
    + frame(156, 208, '50% 18%', 'Сегодня', None, [], '', 'LookCardShop.dc.html', True)
    + flat_frame(156, 208, 'few', None, '12 окт', '') + compose_tile() + '</div>',
    switch('2', '14', mine_href='WardrobeFew.dc.html'), ladder,
    grid([tile('jeans'), tile('sneakers'), SNAP])], wrap=True)

# 7б · первый заход (3А + 3Б): розовая плита, первый образ, пунктирные места его вещей
plate = (f'<a href="AddSheet.dc.html" style="display: flex; flex-direction: column; gap: 4px; margin-top: 12px; padding: 16px; background: #9b3a57; color: #f4efe4; border-radius: 20px; text-decoration: none; {SHADOW}">'
         f'<b style="{UNB}; font-size: 18px; line-height: 22px">Теперь одну свою вещь</b>'
         '<span style="font-size: 14px; line-height: 20px; color: #f4efe4">Сфотографируй свои вещи и собирай из них образы.</span>'
         f'<span style="margin-top: 8px; align-self: flex-start; display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 16px; border-radius: 12px; background: #fdf7f9; color: #272128; font-size: 15px; font-weight: 600">{ic("cam", 18, "#272128")}Снять свою вещь</span></a>')
tomorrow = '<span style="flex: none; width: 140px; height: 186px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 20px; display: flex; align-items: center; justify-content: center; padding: 14px; text-align: center; font-size: 14px; line-height: 20px; font-weight: 600; color: #6b5e64">Завтра утром здесь будет второй</span>'
def slot(key, phrase):
    return (f'<a href="AddSheet.dc.html" style="position: relative; height: 120px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 12px; overflow: hidden; display: flex; align-items: flex-end; justify-content: center; padding-bottom: 8px; text-decoration: none; color: #272128">'
            f'<img src="{K[key]}" alt="" style="position: absolute; left: 12%; top: 8px; width: 76%; height: 64px; object-fit: contain; opacity: .35">'
            f'<span style="position: relative; font-size: 12px; line-height: 15px; font-weight: 700; text-align: center">{phrase}</span></a>')
save('WardrobeFirst', 'Шкаф: первый заход', [header('1 образ · своих вещей пока нет', collect=False), plate,
    shelf_head('Образы'),
    '<div style="display: flex; gap: 12px; margin-top: 10px">' + compose_tile(140, 186, 'ComposerEmpty.dc.html') + frame(140, 186, '50% 18%', 'Новый', None, [], '', 'LookCardShop.dc.html', True) + '</div>',
    switch('0', '3', mine_href='WardrobeFirst.dc.html'),
    '<span style="margin-top: 10px; font-size: 14px; line-height: 20px; color: #6b5e64">Есть похожие? Сними их, и образ станет твоим.</span>',
    grid([slot('sweater', 'Сними свой<br>свитер'), slot('jeans', 'Сними свои<br>джинсы'), slot('coat', 'Сними своё<br>пальто')], 8)], wrap=True)

# 11в · все образы
back = lambda t, sub: (f'<div style="display: flex; align-items: center; gap: 4px; margin: 8px 0 0 -12px">'
                       f'<a href="Wardrobe.dc.html" aria-label="Назад" style="flex: none; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #272128"><svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg></a>'
                       f'<span style="display: flex; flex-direction: column"><b style="{UNB}; font-size: 22px; line-height: 26px">{t}</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span></div>')
save('AllLooks', 'Шкаф: все образы', [back('Образы', '4 образа · новые сверху'),
    '<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 14px">'
    + compose_tile(165, 220)
    + frame(165, 220, '50% 18%', 'Сегодня', None, LOOK_OWN, '')
    + flat_frame(165, 220, 'party', None, '14 окт', 'На выпускной', 'LookCardShop.dc.html', True)
    + flat_frame(165, 220, 'bag', None, '9 окт', '') + '</div>'], wrap=True)

# 11г · карточка образа (тёмный герой как на «Сегодня»; без «Надела»)
HERO = "position: relative; width: 390px; height: 844px; background: #141113; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
btn = lambda label, icon, left=None, right=None: (f'<button type="button" aria-label="{label}" style="position: absolute; {"left: " + str(left) + "px" if left is not None else "right: " + str(right) + "px"}; top: 54px; width: 44px; height: 44px; border: 0; border-radius: 22px; background: rgba(20,17,19,.45); display: flex; align-items: center; justify-content: center">{icon}</button>')
BACK_W = '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg>'
SHARE_W = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 15V4M8 8l4-4 4 4"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/></svg>'
MORE_W = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff; stroke: none"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>'
def look_row(key, sub):
    return (f'<a href="ItemCard.dc.html" style="display: flex; align-items: center; gap: 12px; min-height: 60px; border-bottom: 1px solid #e6d6dc; text-decoration: none; color: #272128">{pack(key, 40, 48, 3, "#f4ebef", 8)}'
            f'<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px; font-weight: 600">{NAMES[key]}</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span>{ic("chev", 18, "#6b5e64", 2)}</a>')
missing = ('<a href="RevealWhere.dc.html" style="display: flex; align-items: center; gap: 12px; min-height: 60px; text-decoration: none; color: #272128"><span style="flex: none; width: 40px; height: 48px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 8px"></span>'
           '<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px; font-weight: 600">Не хватает: закрытые ботинки</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">в магазинах Казани</span></span>' + ic('chev', 18, '#6b5e64', 2) + '</a>')
save('LookCard', 'Шкаф: карточка образа', [
    f'<img src="{TRY}" alt="Образ на тебе" style="position: absolute; left: 0; top: 0; width: 390px; height: 520px; object-fit: cover; object-position: 50% 18%">',
    '<div style="position: absolute; left: 0; top: 0; width: 390px; height: 150px; background: linear-gradient(rgba(20,17,19,.6), rgba(20,17,19,0))"></div>',
    '<div style="position: absolute; left: 0; top: 380px; width: 390px; height: 140px; background: linear-gradient(rgba(20,17,19,0), rgba(20,17,19,.6))"></div>',
    btn('Назад', BACK_W, left=12), btn('Поделиться', SHARE_W, right=64), btn('Ещё: убрать из Шкафа', MORE_W, right=12),
    '<span style="position: absolute; left: 24px; top: 404px; color: #ffffff; font-size: 14px; line-height: 20px; font-weight: 600; text-shadow: 0 1px 8px rgba(0,0,0,.35)">Понравился 21 октября</span>',
    '<button type="button" style="position: absolute; left: 24px; top: 432px; display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 16px 0 12px; border: 0; border-radius: 22px; background: rgba(255,255,255,.14); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32); color: #ffffff; font: inherit; font-size: 14px; font-weight: 600"><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-4-4L4 16v4Z"/></svg>Назвать образ</button>',
    '<section style="position: absolute; left: 0; right: 0; top: 496px; bottom: 0; box-sizing: border-box; padding: 18px 24px 24px; background: #f4ebef; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
    '<b style="font-size: 16px; line-height: 21px">В образе</b><div style="display: flex; flex-direction: column; margin-top: 4px">'
    + look_row('coat', 'Твоя') + look_row('sweater', 'Твоя') + look_row('jeans', 'Твоя') + missing + '</div></section>'], root=HERO, with_nav=False)

def shop_row(key, brand):
    return (f'<a href="RevealWhere.dc.html" style="display: flex; align-items: center; gap: 12px; min-height: 60px; border-bottom: 1px solid #e6d6dc; text-decoration: none; color: #272128">{pack(key, 40, 48, 3, "#f4ebef", 8)}'
            f'<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px; font-weight: 600">{NAMES[key]}</b><span style="display: flex; align-items: center; gap: 4px; font-size: 13px; line-height: 18px; font-weight: 600; color: #9b3a57">'
            '<svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #9b3a57; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round"><path d="M5 8h14l-1.1 12H6.1L5 8Z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/></svg>'
            f'Из магазина · где взять</span></span>{ic("chev", 18, "#6b5e64", 2)}</a>')
lc = open(P + 'LookCard.dc.html').read()
a = lc.index('<b style="font-size: 16px; line-height: 21px">В образе</b>'); b = lc.index('</section>', a)
lc = (lc[:a] + '<b style="font-size: 16px; line-height: 21px">В образе</b><div style="display: flex; flex-direction: column; margin-top: 4px">'
      + shop_row('sweater', 'SELA') + look_row('jeans', 'Твоя') + shop_row('coat', 'Gate31') + '</div>' + lc[b:])
lc = lc.replace('Понравился 21 октября', 'Понравился 14 октября').replace('<title>Шкаф: карточка образа</title>', '<title>Шкаф: образ с вещами из магазина</title>')
open(P + 'LookCardShop.dc.html', 'w').write(lc)

# 11д · карточка вещи (шторка поверх Шкафа)
def with_frames(n):
    pos = ['50% 18%', '50% 34%', '50% 8%'][:n]
    return ''.join(f'<span style="flex: none; width: 72px; height: 96px; border-radius: 12px; overflow: hidden; background: #141113"><img src="{TRY}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: {p}"></span>' for p in pos)
save('ItemCard', 'Шкаф: карточка вещи', [
    '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="Wardrobe" hint-size="390px,844px"></dc-import></div>',
    '<a href="Wardrobe.dc.html" aria-label="Закрыть" style="position: absolute; inset: 0; background: rgba(39,33,40,.42)"></a>',
    '<section role="dialog" aria-label="Свитер оверсайз" style="position: absolute; left: 0; right: 0; bottom: 0; top: 150px; box-sizing: border-box; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
    '<span style="align-self: center; width: 36px; height: 4px; border-radius: 2px; background: #d9c6ce"></span>'
    '<div style="display: flex; justify-content: flex-end; margin: 4px -10px 0 0"><button type="button" aria-label="Ещё: убрать из Шкафа" style="width: 44px; height: 44px; border: 0; background: transparent; display: flex; align-items: center; justify-content: center"><svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: #6b5e64; stroke: none"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></button></div>'
    + pack('sweater', '100%', 240, 16, '#f4ebef', 16) +
    '<b style="margin-top: 14px; font-size: 22px; line-height: 28px">Свитер оверсайз</b>'
    '<a href="ItemCard.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: 6px; min-height: 48px; border-bottom: 1px solid #e6d6dc; text-decoration: none; color: #272128"><span style="font-size: 15px; line-height: 20px">Категория</span><span style="display: flex; align-items: center; gap: 4px; font-size: 15px; font-weight: 600">Свитер · верх' + ic('chev', 16, '#6b5e64', 2) + '</span></a>'
    '<b style="margin-top: 16px; font-size: 16px; line-height: 21px">С чем носить</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Была в 3 образах</span>'
    '<div style="display: flex; gap: 8px; margin-top: 10px">' + with_frames(3) +
    '<a href="Composer.dc.html" style="flex: none; width: 72px; height: 96px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 12px; display: flex; align-items: center; justify-content: center; text-align: center; font-size: 12px; line-height: 15px; font-weight: 600; color: #272128; text-decoration: none">Собрать<br>ещё</a></div>'
    '<a href="FeedQuery.dc.html" style="display: flex; align-items: center; justify-content: space-between; margin-top: 14px; min-height: 52px; border-top: 1px solid #e6d6dc; text-decoration: none; color: #272128"><span style="display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px">Подобрать к ней в магазинах</b><span style="font-size: 13px; line-height: 18px; color: #6b5e64">Низ и обувь к этому свитеру</span></span>' + ic('chev', 18, '#6b5e64', 2) + '</a>'
    '</section>'], root="position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden", with_nav=False)

# 11к–11м · конструктор образа, как сейчас в приложении
CROQUIS = '<img src="/_blob/c0e47b61b6064530d0203820f3a1455c" alt="" aria-hidden="true" style="position: absolute; left: 50%; top: 4%; height: 92%; transform: translateX(-50%); opacity: .5">'
def layer(key, left, top, w, rot, z, h=None):
    hh = f' height: {h}px;' if h else ''
    return (f'<img src="{K[key]}" alt="{NAMES[key]}" style="position: absolute; left: {left}px; top: {top}px; width: {w}px;{hh} object-fit: contain; transform: rotate({rot}deg); z-index: {z}; filter: drop-shadow(0 6px 10px rgba(44,42,38,.18))">')
stage = ('<div style="position: relative; margin-top: 16px; height: 312px; background: #fdf7f9; border-radius: 32px; box-shadow: 0 1px 2px rgba(44,42,38,.04), 0 10px 30px -12px rgba(124,51,80,.18)">'
         + CROQUIS + layer('coat', 44, 26, 120, -3, 1) + layer('sweater', 100, 24, 150, -4, 3) + layer('jeans', 112, 128, 150, 2.5, 2)
         + layer('sneakers', 236, 222, 92, -10, 4) + layer('bag', 18, 236, 46, 12, 4)
         + '<button type="button" aria-label="Скрыть силуэт" style="position: absolute; right: 14px; top: 14px; width: 34px; height: 34px; border: 0; border-radius: 17px; background: #f4ebef; display: flex; align-items: center; justify-content: center; z-index: 5">'
         + '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #9b3a57; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><circle cx="12" cy="5" r="2.5"/><path d="M7 9.5h10M12 9.5v6M12 15.5l-3 6M12 15.5l3 6M7 9.5l-2 5M17 9.5l2 5"/></svg></button></div>')
name_field = ('<label for="look-name" style="position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0)">Название образа</label>'
              '<input id="look-name" type="text" placeholder="Назови образ" style="margin-top: 16px; height: 52px; box-sizing: border-box; padding: 14px 16px; border: 1px solid #e6d6dc; border-radius: 16px; background: #fdf7f9; font: inherit; font-size: 16px; color: #272128">')
def reel(title, current, keys, sel):
    tiles = ['<span style="flex: none; width: 88px; height: 110px; box-sizing: border-box; border: 2px solid #e6d6dc; border-radius: 16px; background: #fdf7f9; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; transform: scale(.92); opacity: .78; font-size: 12px; color: #6b5e64">'
             + '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #6b5e64; stroke-width: 1.8; stroke-linecap: round"><circle cx="12" cy="12" r="8.5"/><path d="M9 9l6 6M15 9l-6 6"/></svg>без вещи</span>']
    for i, k in enumerate(keys):
        on = i == sel
        st = 'border: 2px solid #a8425f; transform: translateY(-2px) scale(1.04);' if on else 'border: 2px solid #e6d6dc; transform: scale(.92); opacity: .78;'
        tiles.append(f'<span style="flex: none; width: 88px; height: 110px; box-sizing: border-box; {st} border-radius: 16px; background: #fdf7f9; padding: 8px; display: flex; align-items: center; justify-content: center"><img src="{K[k]}" alt="{NAMES[k]}" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>')
    return (f'<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 16px"><b style="font-size: 15px; line-height: 20px">{title}</b>'
            f'<span style="font-size: 13px; line-height: 18px; color: #6b5e64">{current}</span><span style="width: 40px"></span></div>'
            '<div role="listbox" style="display: flex; align-items: center; gap: 10px; margin: 8px -20px 0; height: 128px; padding: 0 20px; box-sizing: border-box; background: #ece0e5; border-radius: 16px; overflow: hidden">' + ''.join(tiles) + '</div>')
pill_try = ('<a href="ComposerTryOn.dc.html" style="display: flex; align-items: center; gap: 8px; height: 52px; padding: 0 22px; border-radius: 26px; background: #fdf7f9; box-shadow: inset 0 0 0 1px #e6d6dc, 0 1px 2px rgba(44,42,38,.04), 0 10px 30px -12px rgba(124,51,80,.18); color: #272128; text-decoration: none; font-size: 16px; font-weight: 600">'
            '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #a8425f; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round"><circle cx="12" cy="5" r="2.5"/><path d="M7 9.5h10M12 9.5v6M12 15.5l-3 6M12 15.5l3 6M7 9.5l-2 5M17 9.5l2 5"/></svg>Примерить</a>')
pill_save = f'<a href="Wardrobe.dc.html" style="display: flex; align-items: center; height: 52px; padding: 0 32px; border-radius: 26px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600; {SHADOW}">Сохранить образ</a>'
floating = '<div aria-hidden="true" style="position: absolute; left: 0; right: 0; bottom: 0; height: 150px; background: linear-gradient(rgba(244,235,239,0), #f4ebef 55%)"></div>' + f'<div style="position: absolute; left: 0; right: 0; bottom: 34px; display: flex; justify-content: center; gap: 10px">{pill_try}{pill_save}</div>'
cheader = ('<div style="display: flex; align-items: center; justify-content: space-between; margin: 8px -12px 0">'
           '<a href="Wardrobe.dc.html" aria-label="Назад" style="width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #272128"><svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg></a>'
           f'<b style="{UNB}; font-size: 21px; line-height: 26px">Образ</b>'
           '<button type="button" aria-label="Удалить образ" style="width: 44px; height: 44px; border: 0; background: transparent; display: flex; align-items: center; justify-content: center"><svg width="21" height="21" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #272128; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round"><path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/></svg></button></div>')
CROOT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 20px 0; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
composer_body = [cheader, stage, name_field, reel('Верх', 'Свитер оверсайз', ['sweater', 'dress', 'bag'], 0), reel('Низ', 'Прямые джинсы', ['jeans', 'sneakers'], 0), floating]
save('Composer', 'Конструктор образа', [x for x in composer_body if x is not floating], root=CROOT, with_nav=False, wrap=True)
_c = open(P + 'Composer.dc.html').read(); open(P + 'Composer.dc.html', 'w').write(_c.replace('\n</div>\n</x-dc>', '\n' + floating + '\n</div>\n</x-dc>', 1))

def tryon_sheet(title, chips_html, card_inner, tail):
    return [
        '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="Composer" hint-size="390px,844px"></dc-import></div>',
        '<a href="Composer.dc.html" aria-label="Закрыть" style="position: absolute; inset: 0; background: rgba(39,33,40,.42)"></a>',
        '<section role="dialog" aria-label="Примерка образа" style="position: absolute; left: 0; right: 0; bottom: 0; top: 118px; box-sizing: border-box; padding: 10px 20px 34px; background: #f4ebef; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span style="align-self: center; width: 36px; height: 4px; border-radius: 2px; background: #d9c6ce"></span>'
        f'<h2 style="margin: 16px 0 0; font-size: 22px; line-height: 28px; font-weight: 700">{title}</h2>'
        f'<div style="display: flex; align-items: center; gap: 6px; margin-top: 12px; flex-wrap: wrap">{chips_html}</div>'
        f'<div style="position: relative; align-self: center; margin-top: 16px; width: 300px; height: 400px; border-radius: 20px; overflow: hidden; background: #141113">{card_inner}</div>'
        f'{tail}</section>']
def chip(t, state):
    if state == 'done':
        return f'<span style="display: flex; align-items: center; gap: 4px; height: 32px; padding: 0 12px; border-radius: 16px; background: #ffffff; font-size: 13px; font-weight: 600"><svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #2f5e4e; stroke-width: 2.6; stroke-linecap: round; stroke-linejoin: round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>{t}</span>'
    if state == 'now':
        return f'<span style="display: flex; align-items: center; height: 32px; padding: 0 12px; border-radius: 16px; background: #9b3a57; color: #ffffff; font-size: 13px; font-weight: 600">{t}</span>'
    return f'<span style="display: flex; align-items: center; height: 32px; padding: 0 12px; border-radius: 16px; background: #f6e7ed; color: #6b5e64; font-size: 13px; font-weight: 600">{t}</span>'
SEP = '<span aria-hidden="true" style="color: #6b5e64; font-size: 14px">›</span>'
HER = '/_blob/abc6db1bb16956ee6dedeeb31dccce26'
inprog = (f'<img src="{HER}" alt="" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 20%">'
          '<span style="position: absolute; inset: 0; background: rgba(20,17,19,.55)"></span>'
          '<span role="status" style="position: absolute; left: 0; right: 0; top: 170px; display: flex; flex-direction: column; align-items: center; gap: 12px; color: #ffffff">'
          '<span class="ob-pulse" style="width: 28px; height: 28px; border-radius: 14px; border: 3px solid rgba(255,255,255,.35); border-top-color: #ffffff"></span>'
          '<span style="font-size: 15px; line-height: 20px; font-weight: 600">Надеваем верх…  2 из 3</span></span>')
save('ComposerTryOn', 'Конструктор: примерка идёт', tryon_sheet('Примерка образа', chip('Низ', 'done') + SEP + chip('Верх', 'now') + SEP + chip('Верхний слой', 'todo'), inprog, ''),
     root="position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden", with_nav=False)
ready = (f'<img src="{TRY}" alt="Образ на тебе" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 18%">'
         '<span style="position: absolute; left: 10px; top: 10px; padding: 3px 10px 4px; border-radius: 999px; background: rgba(253,247,249,.94); font-size: 12px; line-height: 16px; font-weight: 600">Примерка</span>')
tail = ('<a href="ComposerTryOn.dc.html" style="margin-top: 14px; height: 48px; display: flex; align-items: center; justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #9b3a57; color: #9b3a57; text-decoration: none; font-size: 15px; font-weight: 600">Другое фото</a>'
        '<p style="margin: 10px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: #6b5e64">Осталось примерок образа: 2.</p>')
save('ComposerResult', 'Конструктор: вот как это на тебе', tryon_sheet('Вот как это на тебе', chip('Низ', 'done') + SEP + chip('Верх', 'done') + SEP + chip('Верхний слой', 'done'), ready, tail),
     root="position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden", with_nav=False)

def empty_reel(title):
    return (f'<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 16px"><b style="font-size: 15px; line-height: 20px">{title}</b>'
            '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">пусто</span><span style="width: 40px"></span></div>'
            '<div style="display: flex; align-items: center; gap: 12px; margin: 8px -20px 0; height: 128px; padding: 0 20px; box-sizing: border-box; background: #ece0e5; border-radius: 16px">'
            '<span style="flex: none; width: 88px; height: 110px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 16px; display: flex; align-items: center; justify-content: center">'
            '<svg width="26" height="26" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #6b5e64; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round"><path d="M8.5 3.5 4 6l1.5 4 2-.8V20h9V9.2l2 .8L20 6l-4.5-2.5a3.5 3.5 0 0 1-7 0Z"/></svg></span>'
            '<a href="AddSheet.dc.html" style="display: flex; align-items: center; height: 44px; padding: 0 16px; border-radius: 22px; background: #9b3a57; color: #ffffff; text-decoration: none; font-size: 15px; font-weight: 600">+ Добавить</a></div>')
stage_empty = ('<div style="position: relative; margin-top: 16px; height: 312px; background: #fdf7f9; border-radius: 32px; box-shadow: 0 1px 2px rgba(44,42,38,.04), 0 10px 30px -12px rgba(124,51,80,.18)">'
               + CROQUIS + '<span style="position: absolute; left: 24px; right: 24px; bottom: 22px; text-align: center; font-size: 14px; line-height: 20px; color: #6b5e64">Выбери вещи ниже — они соберутся в образ</span></div>')
save_off = '<div aria-hidden="true" style="position: absolute; left: 0; right: 0; bottom: 0; height: 150px; background: linear-gradient(rgba(244,235,239,0), #f4ebef 55%)"></div>' + f'<div style="position: absolute; left: 0; right: 0; bottom: 34px; display: flex; justify-content: center"><span aria-disabled="true" style="display: flex; align-items: center; height: 52px; padding: 0 32px; border-radius: 26px; background: #232323; opacity: .4; color: #ffffff; font-size: 16px; font-weight: 600">Сохранить образ</span></div>'
save('ComposerEmpty', 'Конструктор: своих вещей пока нет', [cheader, stage_empty, name_field,
     '<p style="margin: 14px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">В гардеробе пока пусто. Добавь вещи — и собери из них образ.</p>',
     empty_reel('Верх'), empty_reel('Низ')], root=CROOT, with_nav=False, wrap=True)
_c = open(P + 'ComposerEmpty.dc.html').read(); open(P + 'ComposerEmpty.dc.html', 'w').write(_c.replace('\n</div>\n</x-dc>', '\n' + save_off + '\n</div>\n</x-dc>', 1))

# 7б и 11 в дереве Шкафа — отражением тех же экранов (их места на холсте не трогаем)
open(P + 'WardrobeRef.dc.html', 'w').write(page('Шкаф наполнен (это 11)', '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="Wardrobe" hint-size="390px,844px"></dc-import></div>', root="position: relative; width: 390px; height: 844px; background: #f4ebef; overflow: hidden"))
open(P + 'WardrobeFirstRef.dc.html', 'w').write(page('Шкаф: первый заход (это 7б)', '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="WardrobeFirst" hint-size="390px,844px"></dc-import></div>', root="position: relative; width: 390px; height: 844px; background: #f4ebef; overflow: hidden"))

# ---- дерево на холсте: под доской вариантов
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Как Шкаф растёт вместе с вещами', [
   ('WardrobeFirstRef', '7б · Первый заход: своих вещей нет', S('Розовую плиту «Теперь одну свою вещь», «Собрать свой образ», первый образ и пунктирные места его вещей: «Сними свой свитер».', 'Первая своя вещь. Собирать образы может и она сама, не только приложение.', '«Снять свою вещь», место вещи или конструктор (пока пустой).')),
   ('WardrobeFew', '11б · Одна-две свои вещи', S('Образы на ней и раскладкой, строку «Ещё одна вещь, и образ будет весь твой».', 'Лесенка без счётчика и упрёка.', 'Плитка «Снять».')),
   ('WardrobeRef', '11 · Шкаф наполнен', S('Полку образов (на ней или раскладкой; со значком сумки, если есть вещи из магазина), строку «Не хватает к твоим образам», ниже переключатель «Мои 12 · Из магазинов 50» и свои вещи пэкшотами с категориями.', 'Что у неё есть и что из этого собирается.', '«Все 4 ›», тап по образу или вещи, «Собрать свой образ» (нынешний конструктор).'))]),
 ('Куда ведут нажатия', [
   ('AllLooks', '11в · Все образы', S('Все образы сеткой, новые сверху: на ней или раскладкой; первая плитка «Собрать свой образ».', 'Отсюда «Все 4 ›».', 'Тап по образу: карточка.')),
   ('LookCard', '11г · Карточка образа', S('Себя в образе, «Понравился 21 октября», «Назвать образ», вещи строками и «Не хватает … в магазинах ›».', 'Вернуться к образу, поделиться, найти недостающее.', 'Вещь: её карточка. «Не хватает»: магазин с пометкой «Реклама».')),
   ('ItemCard', '11д · Карточка вещи', S('Пэкшот, категорию, «С чем носить» и «Подобрать к ней в магазинах».', 'Поправить вещь, увидеть, где она в деле, докупить к ней.', '«Собрать ещё», магазины или убрать через «…».')),
   ('LookCardShop', '11г′ · Образ с вещами из магазина', S('Образ со значком сумки; у магазинных вещей «Из магазина · где взять».', 'Образы собираются и из отмеченного в магазинах: купить по тапу на вещь.', 'Тап по вещи: шторка с магазином, ценой и «Реклама».')),
   ('WardrobeShop', '11о · Из магазинов', S('Вторая половина «Вещей»: сохранённое из ленты магазинов и положенное «В шкаф» — плитки с ценой, «Дешевле на 500 ₽», чипы по категориям, внизу «Раскупили · 2».', 'Сохранённое живёт в Шкафу, но отдельно от своего: своё открыто по умолчанию, магазинное в одном тапе. Хранится отдельно от вещей Шкафа (избранное).', 'Тап по вещи: её карточка (11п). «Раскупили · 2»: раскупленные (11п‴).'))]),
 ('Вещь из магазина: тап в «Из магазинов»', [
   ('ShopItemCard', '11п · Вещь из магазина', S('Фото 3:4 со слайдером, бренд, название, цена; «Твой размер M есть» и «Похожие ›» в одной строке; «В магазин» (шторка перехода с «Реклама» и erid) и «В шкаф». Сердце сверху залито, повторный тап убирает из сохранённого.', 'Сохранённое, к которому можно вернуться: купить, положить в Шкаф для образов, найти похожее.', '«В шкаф»: 11п′. «В магазин»: шторка 13и. «Похожие»: лента похожих.')),
   ('ShopItemInWardrobe', '11п′ · Уже в Шкафу', S('Вместо «В шкаф» стоит «В Шкафу»; ниже «В образах · 2» теми же кадрами, что на полке Шкафа, и «Собрать ещё» (экран прокручен вниз).', 'Видно, куда она уже пристроена; собрать с ней ещё образ.', 'Тап по образу: его карточка. «Собрать ещё»: конструктор.')),
   ('ShopItemDrop', '11п″ · Подешевела', S('Цена «6 490 ₽» и «на 500 ₽ дешевле, чем при сохранении», без зачёркивания.', 'Повод вернуться и купить; тот же пуш «подешевело» ведёт сюда.', 'Как 11п.')),
   ('ShopItemSold', '11п‴ · Раскупили', S('Фото приглушено, вместо цены «Нет в наличии», главная кнопка «Похожие в магазинах».', 'Не вести в магазин, где вещи нет; без обещаний пуша, которого нет.', '«Похожие»: лента похожих.'))]),
 ('Свой образ: конструктор, как сейчас в приложении', [
   ('Composer', '11к · Конструктор образа', S('Плиту с вещами на контуре фигуры, «Назови образ», рулетки по слотам («Верх», «Низ», …), «Примерить» и «Сохранить образ».', 'Собрать образ самой из своих вещей. Экран уже есть, не перерисовываем.', '«Примерить»: шторка примерки. «Сохранить образ»: обратно в Шкаф.')),
   ('ComposerTryOn', '11л · Примерка идёт', S('Шторку «Примерка образа», шаги «Низ › Верх › Верхний слой», её фото и «Надеваем верх… 2 из 3».', 'Примерка по вещам по очереди.', 'Готово: результат.')),
   ('ComposerResult', '11м · Вот как это на тебе', S('Результат с меткой «Примерка», «Другое фото», «Осталось примерок образа: 2».', 'Увидеть свой образ на себе.', 'Сохранить образ: примерка останется на нём.')),
   ('ComposerEmpty', '11н · Конструктор, своих вещей нет', S('Тот же конструктор: контур фигуры, «В гардеробе пока пусто», в рулетках пунктир и «+ Добавить».', 'Честно: собрать можно самой, просто пока не из чего.', '«+ Добавить»: шторка «Добавить вещь».'))]),
]
H_EDGES = [(0, 0, 'своя вещь'), (0, 1, '3+ вещей'), (1, 0, 'тап по образу'), (2, 0, 'Примерить'), (2, 1, 'готово')]
P_ = PJ = P
c = json.load(open(P + 'canvas.json')); b = c['boards']
road = b['Roadmap.dc.html']
FX, FY = -120, road['y'] + road['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Раскладка 1В: сверху полка образов, ниже вещи пэкшотами с категориями. Счёта «Надела» нет. «Собрать свой образ» ведёт в нынешний конструктор (нижний ряд, как сейчас в приложении). Добавление вещи тоже нынешнее: камера, галерея, категория определяется сама. У каждого экрана справа: что видит, зачем, что дальше.</div>')
for r, (rt, row) in enumerate(ROWS):
    parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: {tops[r] - FY - 116}px; {UNB}; font-size: 26px; line-height: 32px; color: #fdf7f9">{rt}</div>')
    for col, (scr, title, cp) in enumerate(row):
        key = scr + '.dc.html'
        e = b.get(key, {}); e.update(x=col * PC, y=tops[r], w=W, h=H, title=title, is_interactive=True); b[key] = e
        if key not in c['order']: c['order'].append(key)
        parts.append(card(lx(col) + W + 24, tops[r] - FY + 16, title.split(' · ', 1)[-1], cp))
for r, col, text in H_EDGES:
    y = tops[r] - FY + 560; x = lx(col) + W; n = PC - W - 1
    A.seg(True, x, y, n, '#b9a6ae')
    w = len(text) * 9 + 12
    parts.append(label(text, x + n // 2 - w // 2, y - 34, w, '#e6d6dc'))
open(P + 'FlowWardrobe.dc.html', 'w').write(doc('Шкаф: состояния', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowWardrobe.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': 'Шкаф: состояния'}
o = [x for x in c['order'] if x != 'FlowWardrobe.dc.html']
first_screen = 'WardrobeFirstRef.dc.html'
o.insert(o.index(first_screen), 'FlowWardrobe.dc.html')
# «Шкаф» (11) переезжает из полосы вкладок в это дерево: двигаем его в order за доской
c['order'] = o
c['notes']['wardrobe_tree'] = {'x': 0, 'y': FY - 260, 'text': 'Шкаф: состояния', 'kind': 'title1', 'maxW': FW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('tree at', FX, FY, FW, FH)
