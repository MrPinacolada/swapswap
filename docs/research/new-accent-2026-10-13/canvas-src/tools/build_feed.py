# Лента вещей во вкладке «Магазины» (README §21): вертикальная, кадр целиком, дерево состояний.
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_today.py')).read()
g = {'__name__': 'h', 'sys': sys}
exec(compile(src[:src.index("screens = {}")], 'h', 'exec'), g)
P = sys.argv[1] + '/project/'
page, UNB, PLUS_LIGHT, PLUS_DARK, ic0 = g['page'], g['UNB'], g['PLUS_LIGHT'], g['PLUS_DARK'], g['ic']
B_ = lambda h: '/_blob/' + h
HER = B_('abc6db1bb16956ee6dedeeb31dccce26')
TRY = g['TRY']   # она в образе со свитером, джинсами и пальто (примерка с онбординга)
FD34, FC23, FB11, FS11, FBLUR = (B_('843649b60cc87a5d1c61b526c7b5e0e7'), B_('a3de2322715e7a47a99de45d98a731bd'),
                                 B_('b211477338b7a9072b455ace06d72b5c'), B_('68fa3bcef4460b1837d0401b4644f6f7'), B_('6db8f5219989214487bff3b8974795b6'))
K = {'sweater': B_('aec13ef396dd34d8dacf9bbb2f28c982'), 'jeans': B_('70617f69710708fa7db9cfaf55894d94'), 'coat': B_('2a043e6b49fab4b10f417e41ad4ea673'),
     'dress': B_('7ed8c8bda5cf498641c2313ff3c81eb4'), 'sneakers': B_('1e104e1494ce2853a20adb6dba7f4ca0'), 'bag': B_('b8eca116733794bf6f1fa60e38149503')}
DARK = "position: relative; width: 390px; height: 844px; background: #141113; color: #ffffff; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
LIGHT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 84px; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
HEART = 'M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z'
ICON = {
    'x': '<path d="M6 6l12 12M18 6L6 18"/>',
    'heart': f'<path d="{HEART}"/>',
    'out': '<path d="M7 17 17 7M9 7h8v8"/>',
    'similar': '<rect x="8" y="3" width="12" height="15" rx="2"/><path d="M5 7v12a2 2 0 0 0 2 2h9"/>',
    'tryon': '<circle cx="10" cy="5" r="2.2"/><path d="M6.5 21l1.2-8.5h4.6L13.5 21M7.7 12.5 5.5 9.5M12.3 12.5l2.2-3"/><path d="M18.5 3v4M16.5 5h4"/>',
    'hanger': '<path d="M9.8 7a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 17.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 10.5"/><path d="M19 2.5v4M17 4.5h4"/>',
    'hanger_ok': '<path d="M9.8 7a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 17.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 10.5"/><path d="M16.5 4.5l1.6 1.6 3.4-3.6"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    'chev': '<path d="M9 6l6 6-6 6"/>',
    'back': '<path d="M15 6l-6 6 6 6"/>',
    'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    'up': '<path d="M12 19V5M6 11l6-6 6 6"/>',
}
def ic(name, size=24, color='currentColor', w=1.9, fill='none'):
    return f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: {fill}; stroke: {color}; stroke-width: {w}; stroke-linecap: round; stroke-linejoin: round">{ICON[name]}</svg>'

CSS_EXTRA = ('.fd-lift{animation:fd-lift 3.6s cubic-bezier(.65,0,.35,1) infinite}\n'
             '@keyframes fd-lift{0%,30%{transform:none}45%,60%{transform:translateY(-64px)}75%,100%{transform:none}}\n'
             '.fd-ring{animation:fd-spin 1.6s linear infinite}\n@keyframes fd-spin{to{transform:rotate(360deg)}}\n'
             '.fd-bar{animation:fd-bar 2.4s ease-in-out infinite}\n@keyframes fd-bar{0%{width:12%}100%{width:78%}}\n'
             '@media (prefers-reduced-motion: reduce){.fd-lift,.fd-ring,.fd-bar{animation:none}}\n')

# ---- нижние панели вкладок
DNAV = re.search(r'<nav aria-label="Разделы".*?</nav>', open(P + 'Feed.dc.html').read(), re.S).group(0)
assert 'aria-current="page"' in DNAV and PLUS_DARK in DNAV, 'тёмный бар ленты'
def lnav():
    def tab(href, icon, label, cur):
        c, wgt, ac = ('#9b3a57', 700, ' aria-current="page"') if cur else ('#6b5e64', 500, '')
        return f'<a href="{href}"{ac} style="display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; min-height: 48px; text-decoration: none; color: {c}; font-size: 12px; line-height: 14px; font-weight: {wgt}">{ic0(icon)}{label}</a>'
    return ('<nav aria-label="Разделы" style="position: absolute; left: 0; right: 0; bottom: 0; height: 84px; box-sizing: border-box; padding: 6px 8px 24px; background: #fdf7f9; border-top: 1px solid #e6d6dc; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); align-items: start">'
            + tab('Today.dc.html', 'sun', 'Сегодня', False) + tab('Wardrobe.dc.html', 'hanger', 'Шкаф', False) + PLUS_LIGHT
            + tab('Prisms.dc.html', 'prism', 'Стиль', False) + tab('Feed.dc.html', 'bag', 'Магазины', True) + '</nav>')

# ---- вещи: настоящие товары из базы (первый кадр, как в ленте)
RID = json.load(open(os.path.join(here, 'realids.json')))
R_ = lambda n: 'img/' + n + '.jpg'   # фото лежат файлами артефакта рядом с экранами (project/img/)
DRESS = dict(src=R_('ff-dress'), ratio=800 / 1200, alt='Платье миди А-силуэта, Finn Flare', brand='FINN FLARE', title='Платье миди А-силуэта', price='2 999 ₽', photos=4, domain='finn-flare.ru', look=None)
SNEAK = dict(src=R_('ekonika-loafers'), ratio=1, bg='#ffffff', alt='Демисезонные лоферы, Эконика', brand='ЭКОНИКА', title='Демисезонные лоферы', price='6 990 ₽', photos=5,
             look=('Закроет твой образ в офис', 'к нему не хватало обуви', [('sweater', True), ('jeans', True)], 'LookCardShop.dc.html'))
COAT = dict(src=R_('sela-polo'), ratio=728 / 970, alt='Вязаный джемпер-поло из шерсти, SELA', brand='SELA', title='Вязаный джемпер-поло из шерсти', tlines=['Вязаный джемпер-поло', 'из шерсти'], price='3 799 ₽', photos=3, look=None)
BAG = dict(src=R_('cultt-bag'), ratio=900 / 1200, alt='Сумка Celine Belt, The Cultt', brand='THE CULTT', title='Сумка Celine Belt', price='130 000 ₽', photos=4,
           look=('К твоему бежевому пальто', 'её не хватало в образе на каждый день', [('coat', True)], 'LookCardShop.dc.html'))
SIMILAR = dict(src=R_('ostin-dress'), ratio=433 / 600, alt="Платье-кейп, O'STIN", brand="O'STIN", title='Платье-кейп', price='2 999 ₽', photos=3, look=None)
VEST = dict(src=R_('sm-vest'), ratio=900 / 1200, alt='Жилет утеплённый, Спортмастер', brand='СПОРТМАСТЕР', title='Жилет утеплённый Protest', price='6 999 ₽', photos=3, look=None)
JEANS = dict(src=R_('ostin-jeans'), ratio=433 / 600, alt="Укороченные джинсы мом, O'STIN", brand="O'STIN", title='Укороченные джинсы мом', price='1 999 ₽', photos=2, look=None)
COAT_TRY = dict(src=FC23, ratio=416 / 624, alt='Пальто с поясом, SELA', brand='SELA', title='Пальто с поясом из шерсти', price='12 999 ₽', photos=2, look=None)

# Фото на весь экран над баром. Кадр от 0,9 и шире (пэкшот) — целиком, на цвете своего фона,
# как в нынешней ленте (SQUARE_PHOTO_MIN_ASPECT). Остальное — cover от верха: срезаются края по бокам.
# Кадр на весь экран над баром, как в нынешней ленте: от 0,9 и шире — целиком по центру на surface,
# остальное — cover от верха (glassBand.ts: CARD_PRODUCT_CONTAIN, SQUARE_PHOTO_MIN_ASPECT).
def frame(it, dim=None, overlay=''):
    filt = it.get('filt', '')
    if dim: filt = (filt + f' brightness({dim})').strip()
    fs = f'filter: {filt}; ' if filt else ''
    if it['ratio'] >= .9:
        return (f'<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px; overflow: hidden; background: #fdf7f9">'
                f'<img src="{it["src"]}" alt="{it["alt"]}" style="position: absolute; left: 0; top: 185px; width: 390px; height: 390px; object-fit: contain; {fs}">{overlay}</div>')
    return (f'<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px; overflow: hidden; background: #141113">'
            f'<img src="{it["src"]}" alt="{it["alt"]}" style="width: 100%; height: 100%; object-fit: cover; object-position: {it.get("focus", "50% 0%")}; display: block; {fs}">{overlay}</div>')
# Чёрточки кадров сверху по центру, как PhotoDashes (16×3, зазор 5)
def dashes(n, cur=0, top=None):
    if n < 2: return ''
    sp = ''.join(f'<span style="width: 16px; height: 3px; border-radius: 2px; background: {"rgba(255,255,255,.95)" if i == cur else "rgba(255,255,255,.38)"}; box-shadow: 0 0 3px rgba(0,0,0,.25)"></span>' for i in range(n))
    return f'<div aria-label="Фото {cur + 1} из {n}" style="position: absolute; left: 0; right: 0; top: 46px; display: flex; justify-content: center; gap: 5px">{sp}</div>'
BLUR = 'backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px)'
FROST = BLUR
TSH = 'text-shadow: 0 1px 6px rgba(0,0,0,.45)'
GRAD = ''; BOTGRAD = ''   # ни полосы, ни затемнения: размытие только по границам текста (BlurBackdrop)
# Плашка размытия по строке текста: +6 по бокам, 3 сверху у первой и 3 снизу у последней, радиус 8, без тонировки
def plate(html, first=True, last=True, extra=''):
    return (f'<span style="display: block; width: fit-content; max-width: 100%; box-sizing: border-box; margin-left: -6px; padding: {3 if first else 0}px 6px {3 if last else 0}px; border-radius: 8px; {BLUR}; {extra}">{html}</span>')
def head(title='Для тебя', back=None, thumb=None, dot=False):
    btn = 'width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #ffffff; text-decoration: none; position: relative; border: 0; padding: 0; background: transparent'
    th = f'<img src="{thumb[0]}" alt="" style="flex: none; width: 24px; height: 30px; border-radius: 6px; object-fit: cover; object-position: 50% 0">' if thumb else ''
    left = f'<a href="{back}" aria-label="Назад" style="{btn}; flex: none; margin-left: -10px">{ic("back", 24, "#ffffff", 2.2)}</a>' if back else ''
    left += plate(f'<span style="display: flex; align-items: center; gap: 8px">{th}<b style="font-size: 18px; line-height: 24px; {TSH}; white-space: nowrap">{title}</b></span>', extra='margin-left: 0')
    mark = (f'<span aria-label="Идёт поиск" style="position: absolute; right: 4px; top: 6px; width: 15px; height: 15px; display: flex; align-items: center; justify-content: center">'
            + ic('heart', 15, '#141113', 0, '#f4ebef') + f'<span style="position: absolute; inset: 2px; display: flex">{ic("heart", 11, "#d2718e", 0, "#d2718e")}</span></span>') if dot else ''
    return (f'<div style="position: absolute; left: 16px; right: 10px; top: 54px; z-index: 5; display: flex; align-items: center; justify-content: space-between; gap: 8px">'
            f'<div style="display: flex; align-items: center; gap: 4px; min-width: 0">{left}</div>'
            f'<a href="FeedSearch.dc.html" aria-label="Поиск" style="{btn}; flex: none; filter: drop-shadow(0 1px 3px rgba(0,0,0,.45))">{ic("search", 24, "#ffffff", 2.2)}{mark}</a></div>')
def mini(key, own):
    ring = 'box-shadow: 0 0 0 1.5px #fdf7f9; ' if own else ''
    return f'<span style="flex: none; display: flex; align-items: center; justify-content: center; width: 28px; height: 36px; padding: 2px; box-sizing: border-box; background: #fdf7f9; border-radius: 6px; {ring}"><img src="{K[key]}" alt="" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>'
def look_row(look, override=None):
    if not (override or look): return ''
    t, sub, items, href = override or look
    txt = plate(f'<b style="display: block; font-size: 13px; line-height: 17px; {TSH}">{t}</b><span style="display: block; font-size: 12px; line-height: 16px; color: rgba(255,255,255,.88); {TSH}">{sub}</span>')
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 12px; min-height: 44px; margin-top: 8px; text-decoration: none; color: #ffffff">'
            f'<span style="flex: none; display: flex; gap: 4px">{"".join(mini(k, o) for k, o in items)}</span>{txt}</a>')
GLASS = 'background: rgba(255,255,255,.12); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.32)'
PILL = 'flex: none; height: 44px; display: flex; align-items: center; gap: 6px; padding: 0 16px; border-radius: 22px; text-decoration: none; font-size: 15px; font-weight: 600'
TOOLS_ROW = False   # вариант Б: инструменты строкой в нижнем блоке
def tools_row():
    chip = lambda icn, lab, href: (f'<a href="{href}" style="display: flex; align-items: center; gap: 5px; height: 36px; padding: 0 10px; border-radius: 18px; {BLUR}; background: rgba(20,17,19,.18); color: #ffffff; text-decoration: none; font-size: 13px; font-weight: 600; white-space: nowrap; {TSH}">'
                                   + ic(icn, 18, '#ffffff', 1.9) + lab + '</a>')
    return ('<div style="display: flex; gap: 6px; margin-top: 10px">' + chip('similar', 'Похожие', 'FeedSimilar.dc.html')
            + chip('tryon', 'Примерить', 'FeedTryOn.dc.html') + chip('hanger', 'В шкаф', 'FeedInWardrobe.dc.html') + '</div>')
def info(it, saved=False, third=None, look_override=None, price=None, badge='', right=88):
    pr = price if price is not None else f'<span style="flex: none; height: 44px; display: flex; align-items: center; padding: 0 14px; border-radius: 22px; background: #232323; color: #ffffff; font-size: 16px; font-weight: 700">{it["price"]}</span>'
    if third == 'similar':
        cta = f'<a href="FeedSimilar.dc.html" style="{PILL}; background: #fdf7f9; color: #272128">{ic("similar", 18, "#272128", 1.9)}Похожие</a>'
    elif third == 'offline':
        cta = f'<span aria-disabled="true" style="{PILL}; background: rgba(253,247,249,.5); color: rgba(39,33,40,.55)">Нет связи</span>'
    else:
        cta = f'<a href="FeedGo.dc.html" style="{PILL}; background: #fdf7f9; color: #272128">В магазин{ic("out", 16, "#272128", 2.2)}</a>'
    lines = it.get('tlines') or [it['title']]
    title = ''.join(plate(f'<b style="display: block; font-size: 20px; line-height: 25px; font-weight: 700; {TSH}">{ln}</b>', first=False, last=(i == len(lines) - 1)) for i, ln in enumerate(lines))
    brand = plate(f'<span style="display: block; font-size: 12px; line-height: 15px; font-weight: 600; letter-spacing: .36px; color: rgba(255,255,255,.82); {TSH}">{it["brand"]}</span>', first=True, last=False)
    return (f'<div style="position: absolute; left: 18px; right: {right}px; bottom: 128px; display: flex; flex-direction: column; color: #ffffff">'
            + (f'<div style="display: flex; margin-bottom: 10px">{badge}</div>' if badge else '')
            + f'<div style="display: flex; flex-direction: column; padding-left: 6px">{brand}<span style="display: block; height: 3px"></span>{title}</div>'
            + look_row(it.get('look'), look_override) + (tools_row() if TOOLS_ROW else '')
            + f'<div style="display: flex; align-items: center; gap: 8px; margin-top: 12px">{pr}{cta}</div></div>')

# ---- кнопки: варианты раскладки (владелец 15.10: прошлая — «кринж»)
def disc(kind, saved=False, size=52, labels=True):
    if kind == 'like':
        bg = 'background: #a8425f; box-shadow: inset 0 0 0 1.5px rgba(245,198,166,.55)' if saved else f'{BLUR}; background: rgba(20,17,19,.2)'
        body = ic('heart', 28, '#ffffff', 0 if saved else 2.1, '#ffffff' if saved else 'none')
        lab, href = 'Нравится', (None if saved else 'FeedSaved.dc.html')
    else:
        bg = f'{BLUR}; background: rgba(20,17,19,.2)'
        body, lab, href = ic('x', 26, '#ffffff', 2.3), 'Не моё', None
    tag, attr = ('a', f' href="{href}"') if href else ('button', ' type="button"')
    pr = ' aria-pressed="true"' if (kind == 'like' and saved) else ''
    l = f'<span style="font-size: 12px; line-height: 15px; font-weight: 700; color: #ffffff; {TSH}">{lab}</span>' if labels else ''
    return (f'<{tag}{attr}{pr} aria-label="{lab}" style="display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 0; border: 0; background: transparent; font: inherit; text-decoration: none">'
            f'<span style="width: {size}px; height: {size}px; border-radius: {size // 2}px; {bg}; display: flex; align-items: center; justify-content: center">{body}</span>{l}</{tag}>')
def tool(icon, lab, href, on=False, ring=False):
    rg = ('<span class="fd-ring" aria-hidden="true" style="position: absolute; inset: -6px; border-radius: 20px; border: 2.5px solid rgba(255,255,255,.25); border-top-color: #f5c6a6"></span>') if ring else ''
    return (f'<a href="{href}" aria-label="{lab}" style="display: flex; flex-direction: column; align-items: center; gap: 3px; width: 76px; min-height: 44px; text-decoration: none; color: {"#f5c6a6" if on else "#ffffff"}">'
            f'<span style="position: relative; display: flex; filter: drop-shadow(0 1px 3px rgba(0,0,0,.5))">{ic(icon, 28, "currentColor", 1.8)}{rg}</span>'
            f'<span style="font-size: 11px; line-height: 14px; font-weight: 600; color: #ffffff; white-space: nowrap; {TSH}">{lab}</span></a>')
def tools_list(inwardrobe=False, tryon=False, similar=True):
    t = [tool('similar', 'Похожие', 'FeedSimilar.dc.html')] if similar else []
    t.append(tool('tryon', 'Примеряю' if tryon else 'Примерить', 'FeedTryOn.dc.html', ring=tryon))
    t.append(tool('hanger_ok' if inwardrobe else 'hanger', 'В Шкафу' if inwardrobe else 'В шкаф', 'FeedInWardrobe.dc.html', on=inwardrobe))
    return t
RAIL = 'E'
def column(inwardrobe=False, tryon=False, similar=True, saved=False):
    if RAIL == 'E':   # одна плашка у нижнего края; отличаются только «Нравится» и «Не моё»
        if saved:
            like = f'<button type="button" aria-label="Нравится" aria-pressed="true" style="width: 48px; height: 48px; border: 0; border-radius: 24px; background: #a8425f; box-shadow: inset 0 0 0 1.5px rgba(245,198,166,.55); display: flex; align-items: center; justify-content: center">{ic("heart", 26, "#ffffff", 0, "#ffffff")}</button>'
        else:
            like = f'<a href="FeedSaved.dc.html" aria-label="Нравится" style="width: 48px; height: 48px; border-radius: 24px; background: #fdf7f9; display: flex; align-items: center; justify-content: center">{ic("heart", 26, "#a8425f", 2.1)}</a>'
        nope = f'<button type="button" aria-label="Не моё" style="width: 48px; height: 48px; border: 0; border-radius: 24px; background: rgba(255,255,255,.22); box-shadow: inset 0 0 0 1.5px rgba(255,255,255,.35); display: flex; align-items: center; justify-content: center">{ic("x", 24, "#ffffff", 2.3)}</button>'
        div = '<span aria-hidden="true" style="width: 28px; height: 1px; margin: 2px 0; background: rgba(255,255,255,.35)"></span>'
        return (f'<div style="position: absolute; right: 12px; bottom: 128px; width: 76px; padding: 8px 0 12px; box-sizing: border-box; border-radius: 38px; {BLUR}; background: rgba(20,17,19,.24); display: flex; flex-direction: column; align-items: center; gap: 12px">'
                + like + nope + div + ''.join(tools_list(inwardrobe, tryon, similar)) + '</div>')
    if RAIL == 'A':   # одна колонка от самого верха: реакции на кругах, инструменты без кругов
        return (f'<div style="position: absolute; right: 12px; top: 116px; width: 64px; display: flex; flex-direction: column; align-items: center; gap: 14px">'
                + disc('like', saved) + disc('x') + '<span style="height: 10px"></span>' + ''.join(tools_list(inwardrobe, tryon, similar)) + '</div>')
    if RAIL == 'B':   # реакции сверху, инструменты строкой внизу (tools_row)
        return (f'<div style="position: absolute; right: 12px; top: 116px; display: flex; flex-direction: column; align-items: center; gap: 14px">'
                + disc('like', saved) + disc('x') + '</div>')
    if RAIL == 'C':   # реакции одной парной кнопкой под лупой, инструменты колонкой ниже
        seg = (f'<div role="group" aria-label="Реакция" style="display: flex; height: 52px; border-radius: 26px; overflow: hidden; {BLUR}; background: rgba(20,17,19,.24)">'
               f'<button type="button" aria-label="Не моё" style="width: 60px; border: 0; background: transparent; display: flex; align-items: center; justify-content: center">{ic("x", 24, "#ffffff", 2.3)}</button>'
               '<span style="width: 1px; margin: 12px 0; background: rgba(255,255,255,.35)"></span>'
               + (f'<button type="button" aria-label="Нравится" aria-pressed="true" style="width: 60px; border: 0; background: #a8425f; display: flex; align-items: center; justify-content: center">{ic("heart", 26, "#ffffff", 0, "#ffffff")}</button>' if saved else
                  f'<a href="FeedSaved.dc.html" aria-label="Нравится" style="width: 60px; display: flex; align-items: center; justify-content: center">{ic("heart", 26, "#ffffff", 2.1)}</a>') + '</div>')
        return (f'<div style="position: absolute; right: 12px; top: 116px">{seg}</div>'
                f'<div style="position: absolute; right: 12px; top: 260px; width: 64px; display: flex; flex-direction: column; align-items: center; gap: 16px">' + ''.join(tools_list(inwardrobe, tryon, similar)) + '</div>')
    # D: минимум на фото — реакции и «Ещё»
    more = (f'<button type="button" aria-label="Ещё: похожие, примерить, в шкаф" style="display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 0; border: 0; background: transparent; font: inherit">'
            f'<span style="width: 52px; height: 52px; border-radius: 26px; {BLUR}; background: rgba(20,17,19,.2); display: flex; align-items: center; justify-content: center"><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></span>'
            f'<span style="font-size: 12px; line-height: 15px; font-weight: 700; color: #ffffff; {TSH}">Ещё</span></button>')
    return (f'<div style="position: absolute; right: 12px; top: 116px; display: flex; flex-direction: column; align-items: center; gap: 14px">'
            + disc('like', saved) + disc('x') + more + '</div>')
def card_parts(it, saved=False, inwardrobe=False, tryon=False, third=None, look_override=None, dim=None, overlay='', col=True, price=None, badge=''):
    return [frame(it, dim, overlay), dashes(it.get('photos', 1)), (column(inwardrobe, tryon, saved=saved) if col else ''),
            info(it, saved, third, look_override, price, badge, right=(100 if RAIL == 'E' else 88 if RAIL in ('A', 'C') else 18) if not TOOLS_ROW else 88)]

_NEW = set()
def save(name, title, parts, root=DARK, navhtml=None):
    _NEW.add(name)
    open(P + name + '.dc.html', 'w').write(page(title, '\n'.join(parts) + '\n' + (DNAV if navhtml is None else navhtml), root=root).replace('</style>', CSS_EXTRA + '</style>', 1))

# 13 · лента (это же вкладка «Магазины» в полосе вкладок)
save('Feed', 'Лента вещей', card_parts(DRESS) + [GRAD, head()])
save('FeedSquare', 'Лента: пэкшот 1:1', card_parts(SNEAK) + [GRAD, head()])
save('FeedTall', 'Лента: кадр 2:3, своих вещей нет', card_parts(COAT) + [GRAD, head()])
# 13в · первый заход: лента один раз приподнимается и показывает край следующей вещи
lift = ('<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px; overflow: hidden"><div class="fd-lift" style="position: absolute; left: 0; top: 0; width: 390px; height: 844px">'
        + '\n'.join(card_parts(DRESS))
        + f'<div style="position: absolute; left: 0; top: 760px; width: 390px; height: 760px">{frame(COAT)}</div></div></div>')
hint = ('<div style="position: absolute; left: 0; right: 80px; top: 420px; display: flex; justify-content: center"><span style="display: flex; align-items: center; gap: 6px; height: 36px; padding: 0 14px; border-radius: 18px; background: rgba(20,17,19,.62); font-size: 14px; font-weight: 600">'
        + ic('up', 18, '#ffffff', 2.2) + 'Листай вверх</span></div>')
save('FeedNew', 'Лента: первый заход', [lift, GRAD, head(), hint])
# 13г–13ж · что можно сделать с вещью
save('FeedSaved', 'Лента: сохранила', card_parts(DRESS, saved=True) + [GRAD, head()])
save('FeedInWardrobe', 'Лента: положила в Шкаф', card_parts(DRESS, inwardrobe=True, look_override=('Лежит в Шкафу', 'собери с ним образ', [('coat', True), ('sneakers', True)], 'Composer.dc.html')) + [GRAD, head()])
try_ov = ('<div style="position: absolute; left: 0; right: 92px; top: 300px; padding: 0 0 0 24px; display: flex; flex-direction: column; align-items: center; text-align: center">'
          '<b style="font-size: 17px; line-height: 22px">Примеряю пальто на тебе</b>'
          '<span style="margin-top: 4px; font-size: 13px; line-height: 18px; color: rgba(255,255,255,.8)">Около минуты. Листай дальше:<br>готовую покажу следующей</span>'
          '<span style="position: relative; width: 160px; height: 4px; margin-top: 12px; border-radius: 2px; background: rgba(255,255,255,.22); overflow: hidden"><span class="fd-bar" style="position: absolute; left: 0; top: 0; bottom: 0; width: 46%; border-radius: 2px; background: #f5c6a6"></span></span></div>')
TRYIT = dict(COAT_TRY, src=HER, alt='Твоё фото, на него примеряется пальто', focus='50% 30%')
save('FeedTryOn', 'Лента: примерка идёт', [frame(TRYIT, .5, try_ov), BOTGRAD, column(tryon=True), info(COAT_TRY)] + [GRAD, head()])
# 13е′ · примерка готова: приходит следующей карточкой в ленте и сразу лежит в Шкафу образом
TRYDONE = dict(COAT_TRY, src=TRY, alt='Ты в пальто SELA: примерка', focus='50% 18%', photos=3)
done_tag = ('<span style="display: flex; align-items: center; gap: 6px; height: 32px; padding: 0 12px; border-radius: 16px; background: #a8425f; box-shadow: inset 0 0 0 1.5px rgba(245,198,166,.55); font-size: 14px; font-weight: 700">'
            + ic('check', 16, '#ffffff', 2.6) + 'На тебе · примерка</span>')
save('FeedTryOnDone', 'Лента: примерка готова', card_parts(TRYDONE, badge=done_tag, look_override=('Уже в Шкафу образом', 'ты в пальто SELA', [('coat', False)], 'LookCardShop.dc.html')) + [GRAD, head()])
save('FeedSimilar', 'Лента: похожие', card_parts(SIMILAR) + [GRAD, head('Похожие на это платье', back='Feed.dc.html', thumb=(R_('ff-dress'),))])
# 13з · сохранённое: список поверх ленты
def srow(img, brand, title, price, white=False, sold=False, filt=''):
    bg = '#ffffff' if white else '#141113'
    fit = 'contain' if white else 'cover'
    pr = '<span style="font-size: 14px; line-height: 20px; color: #6b5e64">Раскупили</span>' if sold else f'<b style="font-size: 15px; line-height: 20px">{price}</b>'
    btn = ('<a href="FeedSimilar.dc.html" style="flex: none; display: flex; align-items: center; height: 44px; padding: 0 14px; border-radius: 12px; box-shadow: inset 0 0 0 1.5px #9b3a57; color: #9b3a57; text-decoration: none; font-size: 14px; font-weight: 600">Похожие</a>' if sold else
           '<a href="FeedGo.dc.html" style="flex: none; display: flex; align-items: center; gap: 4px; height: 44px; padding: 0 14px; border-radius: 12px; background: #232323; color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 600">В магазин</a>')
    return (f'<div style="display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid #e6d6dc">'
            f'<a href="Feed.dc.html" style="flex: none; display: block; width: 60px; height: 76px; border-radius: 10px; overflow: hidden; background: {bg}"><img src="{img}" alt="" style="width: 100%; height: 100%; object-fit: {fit}; {"filter: " + filt if filt else ""}{"; opacity: .5" if sold else ""}"></a>'
            f'<span style="flex: 1; min-width: 0; display: flex; flex-direction: column"><span style="font-size: 11px; line-height: 14px; font-weight: 700; letter-spacing: .06em; color: #6b5e64">{brand}</span>'
            f'<span style="font-size: 15px; line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{title}</span>{pr}</span>{btn}</div>')
saved_list = [
    '<div style="display: flex; align-items: center; gap: 4px; margin: 8px 0 0 -12px">'
    f'<a href="Feed.dc.html" aria-label="Назад к ленте" style="flex: none; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #272128">{ic("back", 24, "#272128", 2)}</a>'
    '<h1 style="margin: 0; font-size: 22px; line-height: 28px; font-weight: 700">Сохранённое</h1><span style="margin-left: 6px; font-size: 15px; color: #6b5e64">12</span></div>',
    '<div style="display: flex; flex-direction: column; margin-top: 6px">'
    + srow(R_('ff-dress'), 'FINN FLARE', 'Платье миди А-силуэта', '2 999 ₽')
    + srow(R_('ekonika-loafers'), 'ЭКОНИКА', 'Демисезонные лоферы', '6 990 ₽', white=True)
    + srow(R_('sm-vest'), 'СПОРТМАСТЕР', 'Жилет утеплённый Protest', '', sold=True)
    + srow(R_('sela-polo'), 'SELA', 'Вязаный джемпер-поло из шерсти', '3 799 ₽')
    + srow(R_('ostin-dress'), "O'STIN", 'Платье-кейп', '2 999 ₽')
    + srow(R_('cultt-gucci'), 'THE CULTT', 'Сумка Gucci GG Marmont', '90 000 ₽')
    + '</div>']
# 13з «Сохранённое» снят: сохранённое живёт в Шкафу, половина «Из магазинов» (владелец 15.10, вариант Г)

# 13и · «В магазин»: шторка перехода, здесь же «Реклама» и erid
sheet = ('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.62)"></div>'
         '<section role="dialog" aria-label="Переход в магазин" style="position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 24px 34px; background: #fdf7f9; color: #272128; border-radius: 24px 24px 0 0">'
         '<span aria-hidden="true" style="display: block; width: 36px; height: 4px; margin: 0 auto 14px; border-radius: 2px; background: #d8c9cf"></span>'
         f'<div style="display: flex; gap: 14px; align-items: center"><img src="{R_('ff-dress')}" alt="" style="flex: none; width: 64px; height: 84px; border-radius: 10px; object-fit: cover; object-position: 50% 0">'
         f'<span style="display: flex; flex-direction: column; gap: 2px"><span style="font-size: 12px; line-height: 16px; font-weight: 700; letter-spacing: .06em; color: #6b5e64">FINN FLARE</span><b style="font-size: 17px; line-height: 22px; font-weight: 600">Платье миди А-силуэта</b><span style="{UNB}; font-size: 20px; line-height: 26px">2 999 ₽</span></span></div>'
         f'<div style="display: flex; align-items: center; gap: 8px; margin-top: 16px; font-size: 15px; line-height: 20px">{ic("check", 20, "#9b3a57", 2.4)}Твой размер M есть</div>'
         f'<a href="Feed.dc.html" style="margin-top: 18px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Перейти в магазин{ic("out", 18, "#ffffff", 2.2)}</a>'
         '<p style="margin: 10px 0 0; text-align: center; font-size: 14px; line-height: 20px; color: #6b5e64">Покупка и доставка на finn-flare.ru</p>'
         '<p style="margin: 8px 0 0; text-align: center; font-size: 13px; line-height: 18px; color: #4a4046">Реклама. Рекламодатель Finn Flare · erid 2VtzqvbVg1n</p></section>')
save('FeedGo', 'Лента: переход в магазин', card_parts(DRESS) + [GRAD, head(), DNAV, sheet], navhtml='')
# 13к · пришла из «Не хватает … в магазинах»
save('FeedQuery', 'Лента: запрос из Шкафа', card_parts(BAG) + [GRAD, head('Сумка к пальто', back='Wardrobe.dc.html', dot=True)])
# 13л–13о · особые случаи
sk = lambda w, h, mt=0, r=6: f'<span style="display: block; width: {w}; height: {h}px; margin-top: {mt}px; border-radius: {r}px; background: rgba(255,255,255,.12)"></span>'
circ = '<span style="display: block; width: 48px; height: 48px; border-radius: 24px; background: rgba(255,255,255,.14)"></span><span style="display: block; width: 52px; height: 14px; margin-top: 4px; border-radius: 7px; background: rgba(255,255,255,.1)"></span>'
loading = ['<div style="position: absolute; left: 0; top: 0; width: 390px; height: 760px; overflow: hidden"><img src="' + R_('ff-dress') + '" alt="" aria-hidden="true" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 0; filter: blur(16px) brightness(.85); transform: scale(1.1)"></div>',
           BOTGRAD,
           '<div aria-hidden="true" style="position: absolute; right: 12px; bottom: 128px; width: 76px; height: 300px; border-radius: 38px; background: rgba(255,255,255,.12)"></div>',
           '<div aria-label="Загружаю вещь" style="position: absolute; left: 16px; right: 16px; bottom: 120px; display: flex; flex-direction: column">'
           + sk('84px', 12) + sk('190px', 16, 8) + '<div style="display: flex; gap: 4px; margin-top: 12px">' + sk('28px', 36) + sk('28px', 36) + '<span style="margin-left: 6px">' + sk('140px', 12, 4) + sk('100px', 10, 8) + '</span></div>'
           + '<div style="display: flex; gap: 12px; margin-top: 12px">' + sk('76px', 24, 10) + sk('132px', 44, 0, 22) + '</div></div>',
           GRAD, head()]
save('FeedLoading', 'Лента: загрузка', loading)
sold_tag = '<span style="position: absolute; left: 16px; top: 120px; padding: 4px 10px; border-radius: 999px; background: rgba(20,17,19,.72); font-size: 13px; line-height: 18px; font-weight: 600">Раскупили</span>'
save('FeedSoldOut', 'Лента: раскупили', [frame(VEST, .55, sold_tag), BOTGRAD, column(), info(VEST, third='similar', price='<span style="flex: none; font-size: 15px; line-height: 24px; color: rgba(255,255,255,.6); text-decoration: line-through">6 999 ₽</span>')] + [GRAD, head()])
end = ['<div style="position: absolute; left: 24px; right: 24px; top: 250px; display: flex; flex-direction: column; align-items: center; text-align: center">'
       f'<span style="width: 64px; height: 64px; border-radius: 32px; background: rgba(255,255,255,.08); display: flex; align-items: center; justify-content: center">{ic("check", 30, "#f5c6a6", 2)}</span>'
       f'<h1 style="margin: 18px 0 0; {UNB}; font-size: 26px; line-height: 30px">На сегодня всё</h1>'
       '<p style="margin: 8px 0 0; font-size: 15px; line-height: 21px; color: rgba(255,255,255,.78)">Завтра утром здесь будут новые вещи под тебя</p>'
       f'<button type="button" style="margin-top: 26px; width: 100%; height: 56px; border: 0; border-radius: 13px; background: #fdf7f9; color: #272128; display: flex; align-items: center; justify-content: center; gap: 8px; font: inherit; font-size: 16px; font-weight: 600">{ic("search", 20, "#272128", 2)}Найти что-то своё</button>'
       f'<a href="WardrobeShop.dc.html" style="margin-top: 10px; width: 100%; height: 48px; display: flex; align-items: center; justify-content: center; border-radius: 13px; {GLASS}; color: #ffffff; text-decoration: none; font-size: 15px; font-weight: 600">Сохранённое в Шкафу · 12</a></div>',
       head()]
save('FeedEnd', 'Лента: конец', end)
offline_pill = ('<div style="position: absolute; left: 0; right: 0; top: 120px; z-index: 6; display: flex; justify-content: center"><span role="status" style="display: flex; align-items: center; height: 32px; padding: 0 14px; border-radius: 16px; background: rgba(20,17,19,.8); box-shadow: inset 0 0 0 1px rgba(255,255,255,.18); font-size: 13px; font-weight: 600">Нет связи · листаю загруженное</span></div>')
save('FeedOffline', 'Лента: нет связи', card_parts(JEANS, third='offline') + [GRAD, head(), offline_pill])

# 13п–13р · поиск: нынешний из приложения, без изменений (владелец 15.10: «там работает прекрасно»)
SROOT = "position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
def sfield(text=None):
    val = (f'<span style="flex: 1; min-width: 0; font-size: 15px; line-height: 20px; color: #272128; white-space: nowrap; overflow: hidden">{text}</span>'
           + '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none"><circle cx="12" cy="12" r="10" fill="#6b5e64"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7" stroke="#fdf7f9" stroke-width="2" stroke-linecap="round"/></svg>') if text else \
          '<span style="flex: 1; min-width: 0; font-size: 15px; line-height: 20px; color: #6b5e64; white-space: nowrap; overflow: hidden">Например, джинсы с принтом</span>'
    return ('<div style="position: absolute; left: 20px; right: 20px; top: 70px; height: 40px; display: flex; align-items: center; gap: 10px">'
            '<label style="flex: 1; min-width: 0; height: 36px; display: flex; align-items: center; gap: 8px; padding: 0 12px; box-sizing: border-box; border-radius: 16px; background: #fdf7f9; border: 1px solid #e6d6dc">'
            + ic('search', 18, '#6b5e64', 2) + val + '</label>'
            '<a href="Feed.dc.html" style="flex: none; min-height: 44px; display: flex; align-items: center; font-size: 15px; font-weight: 600; color: #a8425f; text-decoration: none">Отмена</a></div>')
def axis_chip(t):
    return (f'<span style="height: 36px; display: flex; align-items: center; gap: 4px; padding: 0 12px; border-radius: 18px; background: #ece0e5; font-size: 14px; font-weight: 500; color: #272128">{t}'
            '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #6b5e64; stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round"><path d="M6 9l6 6 6-6"/></svg></span>')
def understood(t, dot=None, n=None):
    d = f'<span style="width: 12px; height: 12px; border-radius: 6px; background: {dot}; box-shadow: 0 0 0 1px rgba(255,255,255,.4)"></span>' if dot else ''
    nn = f'<span style="font-size: 12px; font-weight: 400; color: rgba(255,255,255,.7)">{n}</span>' if n else ''
    return f'<span style="height: 32px; display: flex; align-items: center; gap: 6px; padding: 0 12px; border-radius: 16px; background: #272128; color: #ffffff; font-size: 13px; font-weight: 600">{d}{t}{nn}</span>'
def recent(t):
    return (f'<div style="display: flex; align-items: center; gap: 12px; min-height: 44px">'
            '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: #6b5e64; stroke-width: 1.9; stroke-linecap: round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'
            f'<span style="flex: 1; font-size: 16px; line-height: 21px">{t}</span>'
            f'<span aria-label="Убрать из недавнего" style="width: 44px; height: 44px; margin-right: -13px; display: flex; align-items: center; justify-content: center">{ic("x", 18, "#6b5e64", 2)}</span></div>')
LAB = 'font-size: 13px; line-height: 17px; font-weight: 600; color: #6b5e64'
empty_body = ('<div style="position: absolute; left: 20px; right: 20px; top: 122px; display: flex; flex-direction: column; gap: 20px">'
              f'<div style="display: flex; flex-direction: column; gap: 10px"><span style="{LAB}">Или выбери</span>'
              '<div style="display: flex; flex-wrap: wrap; gap: 8px">' + ''.join(axis_chip(t) for t in ('Категория', 'Размер', 'Цвет', 'Цена', 'Ещё')) + '</div></div>'
              f'<div style="display: flex; flex-direction: column; gap: 4px"><span style="{LAB}">Недавнее</span>'
              + recent('джинсы с принтом') + recent('платье миди') + recent('сумка к пальто') + '</div></div>')
save('FeedSearch', 'Лента: поиск открыт', [sfield(), empty_body], root=SROOT)
typed_body = ('<div style="position: absolute; left: 20px; right: 20px; top: 122px; display: flex; flex-direction: column; gap: 20px">'
              '<a href="FeedQuery.dc.html" style="min-height: 52px; display: flex; align-items: center; gap: 10px; padding: 0 14px; box-sizing: border-box; border-radius: 16px; background: #fdf7f9; border: 1px solid #e6d6dc; text-decoration: none; color: #272128">'
              + ic('search', 20, '#272128', 2) + '<b style="flex: 1; font-size: 16px; line-height: 21px; font-weight: 600">Искать «джинсы с принтом»</b><span style="font-size: 13px; color: #6b5e64">939 товаров</span></a>'
              f'<div style="display: flex; flex-direction: column; gap: 10px"><span style="{LAB}">Так тебя поняли</span>'
              '<div style="display: flex; flex-wrap: wrap; gap: 8px">' + understood('Джинсы', n='939') + understood('Синий', dot='#3b5b9a') + understood('С принтом') + understood('до 3 000 ₽') + '</div></div></div>')
save('FeedSearchTyped', 'Лента: поиск, ввела запрос', [sfield('джинсы с принтом'), typed_body], root=SROOT)


# в дереве главная лента — отражением экрана из полосы вкладок
open(P + 'FeedRef.dc.html', 'w').write(page('Лента вещей (это 13)', '<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="Feed" hint-size="390px,844px"></dc-import></div>', root=DARK))

# «Не хватает … в магазинах ›» и стилист ведут в ленту с запросом, а не в каталог
for f in ('Wardrobe', 'ItemCard', 'TodayScroll', 'TodayEvent'):   # стилист теперь из build_stylist.py
    s = open(P + f + '.dc.html').read()
    assert 'href="Shops.dc.html"' in s or 'href="FeedQuery.dc.html"' in s, f
    open(P + f + '.dc.html', 'w').write(s.replace('href="Shops.dc.html"', 'href="FeedQuery.dc.html"'))

# ---- дерево на холсте: под деревом Шкафа
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Одна вещь на экран, кадр целиком', [
   ('FeedRef', '13 · Лента', S('Фото на весь экран. Внизу на матовом стекле бренд, название, цена и «В магазин». Справа внизу одна плашка: сверху кругами «Нравится» и «Не моё», ниже «Похожие», «Примерить», «В шкаф».', 'Фото главное, как в TikTok. Текст как в нынешней свайп-ленте: белый, под строками размытие по их границам. Все кнопки в одном месте у большого пальца, реакции выделены.', 'Листает вверх: следующая вещь (пропуск по вниманию, прячется на несколько дней). Крестик: твёрдое «не моё». Тап по названию: нынешний экран товара.')),
   ('FeedSquare', '13а · Пэкшот 1:1', S('Квадратный пэкшот целиком, на цвете своего фона во весь экран. Редкий случай, когда есть подпись про образ: вещь закрывает пустое место в её образе («Закроет твой образ в офис · к нему не хватало обуви»).', 'Пэкшот не режем. Подпись про образ только там, где мы уверены; на остальных её нет, иначе выйдет «подходит всё подряд».', 'Как на 13.')),
   ('FeedTall', '13б · Снимок по пояс', S('Тёмная вещь на сером фоне, снимок по пояс; подписи про образ нет, как у большинства вещей.', 'Проверка раскладки на другом типе снимка магазина.', 'Как на 13.')),
   ('FeedNew', '13в · Первый заход', S('Лента один раз приподнимается и показывает край следующей вещи, «Листай вверх».', 'Объяснить жест без затемнений и окон.', 'Первое листание: подсказка больше не появляется.'))]),
 ('Что можно сделать с вещью', [
   ('FeedSaved', '13г · Сохранила', S('«Нравится» в плашке залито, как на «Сегодня». Без вспышек и всплывашек.', 'Запомнить вещь и сказать алгоритму «да». Двойной тап по фото делает то же.', 'Вещь в Шкафу, половина «Из магазинов» (11о). Повторный тап снимает.')),
   ('FeedInWardrobe', '13д · Положила в Шкаф', S('«В шкаф» залито, подпись «В Шкафу»; строка внизу: «Лежит в Шкафу · собери с ним образ».', 'Магазинная вещь ложится в Шкаф со значком сумки, из неё собирают образы.', 'Тап по строке: конструктор образа.')),
   ('FeedTryOn', '13е · Примерка идёт', S('Её фото приглушено, «Примеряю пальто на тебе», «Около минуты. Листай дальше: готовую покажу следующей»; у «Примерить» кольцо.', 'Примерка на её фото, без счётчиков, и не держит её на месте.', 'Готово: следующей карточкой в ленте идёт она в этом пальто (13е′). Нет её фото: экран съёмки.')),
   ('FeedTryOnDone', '13е′ · Примерка готова', S('Она в пальто на весь экран с меткой «На тебе · примерка»; ниже то же пальто: бренд, цена, «В магазин»; строка «Уже в Шкафу образом».', 'Результат приходит туда, где она сейчас: следующей вещью в ленте, без всплывашек. И не теряется: образ сразу в Шкафу со значком сумки.', 'Ушла из ленты: эта карточка первой, когда вернётся. Приложение закрыто: пуш «Пальто на тебе готово».')),
   ('FeedSimilar', '13ж · Похожие', S('Шапка «‹ Похожие на это платье» с миниатюрой исходного; дальше лента вещей того же типа и фасона: другой цвет, другой магазин, другая цена.', 'Нравится фасон, но не цвет или цена: найти такое же, не уходя из ленты.', '‹ возвращает к исходному платью. Для алгоритма это как поиск: интерес к такому фасону.'))]),
 ('Куда ведёт', [
   ('FeedGo', '13и · «В магазин»: шторка', S('Вещь, цену, «Твой размер M есть», «Покупка и доставка на сайте магазина», «Перейти в магазин», куда откроется, и мелко «Реклама», рекламодатель и erid.', 'Маркировка не на карточке, а в момент перехода (решение владельца 15.10).', '«Перейти»: сайт магазина внутри приложения, возврат на ту же вещь.')),
   ('FeedQuery', '13к · Пришла из «Не хватает»', S('Шапка «‹ Сумка к пальто», точка на лупе; первой идёт сумка с подписью «К твоему бежевому пальто».', 'Строки «Не хватает … в магазинах» в Шкафу, на «Сегодня» и у стилиста ведут сразу в ленту с запросом.', '‹ возвращает туда, откуда пришла; запрос сбрасывается в поиске.')),
   ('FeedSearch', '13п · Поиск открыт', S('Нынешний поиск из приложения без изменений: поле «Например, джинсы с принтом», «Отмена», чипы «Категория · Размер · Цвет · Цена · Ещё», «Недавнее».', 'Найти конкретное словами; запросы учат ленту.', 'Чип раскрывает ось прямо под рядом; ввод: 13р.')),
   ('FeedSearchTyped', '13р · Ввела запрос', S('«Искать «джинсы с принтом»» с числом товаров и «Так тебя поняли»: «Джинсы 939», «Синий», «С принтом», «до 3 000 ₽».', 'Видно, как приложение поняло слова, до того как она нажмёт.', 'Тап: лента с запросом, точка-сердечко на лупе (как 13к).'))]),
 ('Особые случаи', [
   ('FeedLoading', '13л · Загрузка', S('Размытый кадр и серые строки на своих местах, без спиннера.', 'Экран не прыгает, когда вещь догрузится.', 'Вещь проявляется на том же месте.')),
   ('FeedSoldOut', '13м · Раскупили', S('Кадр приглушён, «Раскупили», цена зачёркнута; вместо «В магазин» главная кнопка «Похожие».', 'Не вести в магазин, где вещи уже нет.', '«Похожие»: лента похожих (13ж).')),
   ('FeedEnd', '13н · Конец ленты', S('«На сегодня всё», «Завтра утром здесь будут новые вещи под тебя», «Найти что-то своё» и «Сохранённое · 12».', 'Честный конец вместо бесконечной подмешки.', 'Поиск или сохранённое в Шкафу (11о).')),
   ('FeedOffline', '13о · Нет связи', S('Загруженные вещи листаются, плашка «Нет связи» под шапкой, «В магазин» неактивна.', 'Не терять место и то, что уже загружено.', 'Связь вернулась: плашка уходит сама.'))]),
]
H_EDGES = [(0, 0, 'листает вверх'), (0, 1, 'листает'), (1, 2, 'готово'), (2, 2, 'вводит')]
c = json.load(open(P + 'canvas.json')); b = c['boards']
wt = b['FlowWardrobe.dc.html']
FX, FY = -120, wt['y'] + wt['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Вертикальная лента: одна вещь на экран, листаешь вверх. Алгоритм выдачи тот же (README §21): листание и крестик значат пропуск, сердце сохраняет, подпись про образ только когда уверены, «В шкаф» кладёт в Шкаф, «В магазин» считается уходом в магазин. Поиск нынешний (панель поверх ленты, точка на лупе), не перерисовываем. Без «Каталога», Kids, «Поделиться» и «Дуэли». У каждого экрана справа: что видит, зачем, что дальше.</div>')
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
open(P + 'FlowFeed.dc.html', 'w').write(doc('Магазины: лента', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowFeed.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': 'Магазины: лента'}
o = [x for x in c['order'] if x != 'FlowFeed.dc.html']
o.insert(o.index('FeedRef.dc.html'), 'FlowFeed.dc.html')
c['order'] = o
c['notes']['feed_tree'] = {'x': 0, 'y': FY - 260, 'text': 'Магазины: лента', 'kind': 'title1', 'maxW': FW - 240}
# каталога нет (владелец 15.10): доска 14 уходит, вкладка 13 — новая лента
b.pop('Shops.dc.html', None); c['order'] = [x for x in c['order'] if x != 'Shops.dc.html']
b['Feed.dc.html']['title'] = '13 · Лента вещей'

for k in ['FeedSavedList.dc.html', 'FlowSavedVar.dc.html', 'SavedVarA.dc.html', 'SavedVarB.dc.html', 'SavedVarC.dc.html', 'SavedVarD.dc.html', 'SavedVarD2.dc.html']:
    b.pop(k, None); c['order'] = [o for o in c['order'] if o != k]
    if os.path.exists(P + k): os.remove(P + k)
c['notes'].pop('saved_var', None)
# доска вариантов кнопок снята: владелец 15.10 выбрал свою раскладку (одна плашка внизу)
for k in ['FeedVarA.dc.html', 'FeedVarB.dc.html', 'FeedVarC.dc.html', 'FeedVarD.dc.html', 'FlowFeedVar.dc.html']:
    b.pop(k, None)
    if os.path.exists(P + k): os.remove(P + k)
c['order'] = [k for k in c['order'] if not k.startswith('FeedVar') and k != 'FlowFeedVar.dc.html']
c['notes'].pop('feed_var', None)
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('tree at', FX, FY, FW, FH, 'screens', sorted(_NEW))
