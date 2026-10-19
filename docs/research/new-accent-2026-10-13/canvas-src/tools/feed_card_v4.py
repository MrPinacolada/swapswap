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
    return f'<div aria-label="Фото {cur + 1} из {n}" style="position: absolute; left: 0; right: 0; top: 104px; display: flex; justify-content: center; gap: 5px">{sp}</div>'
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
    chip = lambda icn, lab, href: (f'<a href="{href}" style="display: flex; align-items: center; gap: 6px; height: 36px; padding: 0 12px; border-radius: 18px; {BLUR}; background: rgba(20,17,19,.18); color: #ffffff; text-decoration: none; font-size: 13px; font-weight: 600; {TSH}">'
                                   + ic(icn, 18, '#ffffff', 1.9) + lab + '</a>')
    return ('<div style="display: flex; gap: 8px; margin-top: 10px">' + chip('similar', 'Похожие', 'FeedSimilar.dc.html')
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
    return (f'<div style="position: absolute; left: 18px; right: {right}px; bottom: 116px; display: flex; flex-direction: column; color: #ffffff">'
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
    return (f'<a href="{href}" aria-label="{lab}" style="display: flex; flex-direction: column; align-items: center; gap: 3px; width: 64px; min-height: 44px; text-decoration: none; color: {"#f5c6a6" if on else "#ffffff"}">'
            f'<span style="position: relative; display: flex; filter: drop-shadow(0 1px 3px rgba(0,0,0,.5))">{ic(icon, 28, "currentColor", 1.8)}{rg}</span>'
            f'<span style="font-size: 12px; line-height: 15px; font-weight: 600; color: #ffffff; {TSH}">{lab}</span></a>')
def tools_list(inwardrobe=False, tryon=False, similar=True):
    t = [tool('similar', 'Похожие', 'FeedSimilar.dc.html')] if similar else []
    t.append(tool('tryon', 'Примеряю' if tryon else 'Примерить', 'FeedTryOn.dc.html', ring=tryon))
    t.append(tool('hanger_ok' if inwardrobe else 'hanger', 'В Шкафу' if inwardrobe else 'В шкаф', 'FeedInWardrobe.dc.html', on=inwardrobe))
    return t
RAIL = 'A'
def column(inwardrobe=False, tryon=False, similar=True, saved=False):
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
            info(it, saved, third, look_override, price, badge, right=(88 if RAIL in ('A', 'C') else 18) if not TOOLS_ROW else 88)]

