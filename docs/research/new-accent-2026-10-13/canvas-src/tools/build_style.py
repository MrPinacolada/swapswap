# Вкладка «Стиль» 2.0 (README §24): мудборд + звёзды. Два героя из разного материала (светлый коллаж и ночная
# бумага рубрики канала), строка Нити. Детали из нынешних компонентов: колода свайпа, чипы фильтров, лента роста.
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_shkaf.py')).read()
g = {'__name__': 'sk', 'sys': sys, '__file__': os.path.join(here, 'build_shkaf.py')}
exec(compile(src[:src.index('# 11 · наполненный шкаф')], 'sk', 'exec'), g)
P, page0, ic, UNB, K, NAMES, mini = g['P'], g['page'], g['ic'], g['UNB'], g['K'], g['NAMES'], g['mini']
t = open(os.path.join(here, 'build_today.py')).read()
gt = {'__name__': 't', 'sys': sys}
exec(compile(t[:t.index("screens = {}")], 't', 'exec'), gt)
PLUS_LIGHT = gt['PLUS_LIGHT']
pp = json.load(open(os.path.join(here, 'passports.json')))['passports']
PASS = {p['n']: p for p in pp}
ZOD = {s['key']: s for s in json.load(open(os.path.join(here, 'zodiac-profiles.json')))['signs']}
SC = ZOD['scorpio']

NIGHT, CREAM, NMUTED, LINE_N, GLYPH_C, DOT, CONST, PLANE = '#1C1B36', '#F4EAEB', '#B9AFB7', '#D7406B', '#2E2D4F', '#E8D9B5', '#6F6C8E', '#232240'
BOARD = lambda n: f'mood/board-{n}.jpg'
MI = lambda n: f'mood/{n}.jpg'
ROOT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 84px; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
SROOT = ROOT.replace('padding: 54px 24px 84px', 'padding: 54px 24px 34px')
PAPER = '#F3EEE7'   # бумага досок владельца: фон всего флоу мудборда (владелец 16.10: фон прохождения уникальный)
MROOT = SROOT.replace('background: #f4ebef', 'background: ' + PAPER)
def wash(colors):
    # её палитра проступает сквозь бумагу и растёт по мере ответов: размытые пятна цвета, без текста поверх
    spots = [(-90, 40, 300), (250, -60, 280), (-40, 420, 260), (230, 330, 240), (90, 640, 300), (260, 600, 260)]
    out = []
    for i, h in enumerate(colors[:6]):
        x, y, d = spots[i]
        out.append(f'<span style="position: absolute; left: {x}px; top: {y}px; width: {d}px; height: {d}px; border-radius: 50%; background: {h}; opacity: .42; filter: blur(70px)"></span>')
    return '<div aria-hidden="true" style="position: absolute; inset: 0; overflow: hidden">' + ''.join(out) + '</div>'
NROOT = f"position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 34px; display: flex; flex-direction: column; background: {NIGHT}; color: {CREAM}; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
SYM = "font-family: 'Noto Sans Symbols', 'Apple Symbols', 'Segoe UI Symbol', sans-serif"

def page(title, body, root=ROOT):
    s = page0(title, body, root=root)
    return s.replace('family=Unbounded:wght@700;800&amp;display=swap', 'family=Unbounded:wght@700;800&amp;family=Noto+Sans+Symbols&amp;display=swap')

CHEV = ic('chev', 18, '#6b5e64', 2)
BACK = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round"><path d="M15 6l-6 6 6 6"/></svg>'
XI = lambda c='#272128': f'<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: {c}; stroke-width: 2.2; stroke-linecap: round"><path d="M6 6l12 12M18 6L6 18"/></svg>'
HEART_W = '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" style="fill: #ffffff"><path d="M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z"/></svg>'
HEART_O = '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #272128; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z"/></svg>'
CHECK = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #ffffff; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>'
SHARE = lambda c='#272128': f'<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {c}; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M12 15V4M8 8l4-4 4 4"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/></svg>'

def nav(cur='Prisms.dc.html'):
    def tab(href, icon, label):
        on = href == cur
        c, wgt, ac = ('#9b3a57', 700, ' aria-current="page"') if on else ('#6b5e64', 500, '')
        return f'<a href="{href}"{ac} style="display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; min-height: 48px; text-decoration: none; color: {c}; font-size: 12px; line-height: 14px; font-weight: {wgt}">{ic(icon)}{label}</a>'
    return ('<nav aria-label="Разделы" style="position: absolute; left: 0; right: 0; bottom: 0; height: 84px; box-sizing: border-box; padding: 6px 8px 24px; background: #fdf7f9; border-top: 1px solid #e6d6dc; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); align-items: start">'
            + tab('Today.dc.html', 'sun', 'Сегодня') + tab('Wardrobe.dc.html', 'hanger', 'Шкаф') + PLUS_LIGHT + tab('Prisms.dc.html', 'prism', 'Стиль') + tab('Feed.dc.html', 'bag', 'Магазины') + '</nav>')

_NEW = []
def save(name, title, parts, root=ROOT, with_nav=False, extra='', bg=''):
    # экраны без таб-бара растягивают колонку (колода и «margin-top: auto» у кнопок), вкладка — нет (лишнее уходит под край)
    wrap = 'flex: none' if with_nav else 'flex: 1; min-height: 0'
    body = bg + f'<div style="position: relative; {wrap}; display: flex; flex-direction: column">\n' + '\n'.join(parts) + '\n</div>' + ('\n' + nav() if with_nav else '') + extra
    open(P + name + '.dc.html', 'w').write(page(title, body, root=root)); _NEW.append(name)

def h1(t, mt=12): return f'<h1 style="margin: {mt}px 0 0; {UNB}; font-size: 26px; line-height: 30px">{t}</h1>'
def sub(t): return f'<p style="margin: 8px 0 0; font-size: 15px; line-height: 21px; color: #6b5e64; text-wrap: pretty">{t}</p>'
def topbar(left, right='Потом', href='Prisms.dc.html'):
    return (f'<div style="display: flex; align-items: center; justify-content: space-between; margin-top: 4px; min-height: 44px"><span style="font-size: 13px; line-height: 18px; font-weight: 600; color: #6b5e64">{left}</span>'
            f'<a href="{href}" style="display: flex; align-items: center; min-height: 44px; font-size: 15px; font-weight: 600; text-decoration: none; color: #6b5e64">{right}</a></div>')
BTN = lambda t, href, dark=True, h=56: (f'<a href="{href}" style="height: {h}px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600; '
                                        + ('background: #232323; color: #ffffff' if dark else 'box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128') + f'">{t}</a>')
def palette_dots(hexes, size=20, gap=6, ring='#fdf7f9'):
    return '<span style="display: flex; gap: ' + str(gap) + 'px">' + ''.join(f'<span style="width: {size}px; height: {size}px; border-radius: {size // 2}px; background: {h}; box-shadow: 0 0 0 1px {ring}"></span>' for h in hexes) + '</span>'

# ---------- строка Нити (контакт, §23.2)
def nit_avatar(size=44):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 40 40" aria-hidden="true" style="flex: none; display: block"><circle cx="20" cy="20" r="20" fill="#9b3a57"/>'
            '<path d="M10.5 30.5 L26.5 12.5" stroke="#fdf7f9" stroke-width="2.1" stroke-linecap="round"/><ellipse cx="25.6" cy="13.6" rx="1.05" ry="2.3" transform="rotate(41.6 25.6 13.6)" fill="#9b3a57" stroke="#fdf7f9" stroke-width="1.2"/>'
            '<path d="M25.6 13.6 C 31 9.5, 35.5 15.5, 31 19 C 26.5 22.5, 22 28, 26.5 30.5 C 30.5 32.5, 33.5 28, 30.5 26" fill="none" stroke="#f3dde4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
def nit_row(last='Помню платье с пальто к выставке. На день рождения можно смелее…', when='11:20', mt=16):
    return (f'<a href="Stylist.dc.html" style="display: flex; align-items: center; gap: 12px; margin-top: {mt}px; min-height: 72px; box-sizing: border-box; padding: 12px 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; text-decoration: none; color: #272128">{nit_avatar(44)}'
            f'<span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px"><span style="display: flex; justify-content: space-between; align-items: baseline"><b style="font-size: 16px; line-height: 20px">Нить</b><span style="font-size: 12px; color: #6b5e64">{when}</span></span>'
            f'<span style="font-size: 14px; line-height: 18px; color: #6b5e64; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{last}</span></span>{CHEV}</a>')

# карточка Нити на вкладке (владелец 19.10: «Нить теряется, сделать такой же красивой, как остальные блоки»):
# третий материал — глубокая роза Нити, нитка-завиток водяным знаком, кремовый текст; та же сетка, что у двух других
ROSE, ROSE_INK, ROSE_MUTED = '#9b3a57', '#fdf7f9', '#f3dde4'
def nit_card(last=None, when=''):
    thread = ('<svg width="260" height="200" viewBox="0 0 40 30" aria-hidden="true" style="position: absolute; right: -34px; top: -8px; fill: none; stroke: rgba(243,221,228,.22); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round">'
              '<path d="M-2 31 L26.5 1.5"/><path d="M26.5 1.5 C 32 -2.5, 37 3.5, 32.5 7 C 28 10.5, 23 16, 28 18.5 C 32 20.5, 35.5 16, 32.5 14"/></svg>')
    if last:
        body = (f'<span style="margin-top: 10px; max-width: 230px; font-size: 15px; line-height: 21px; color: {ROSE_INK}; text-wrap: pretty; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical">«{last}»</span>'
                f'<span style="margin-top: 4px; font-size: 13px; line-height: 17px; color: {ROSE_MUTED}">{when}</span>')
        btn = 'Продолжить'
    else:
        body = f'<span style="margin-top: 10px; max-width: 230px; font-size: 15px; line-height: 21px; color: {ROSE_INK}; text-wrap: pretty">ИИ-стилист. Спроси, что надеть, с чем носить и чего не хватает.</span>'
        btn = 'Спросить'
    return ('<a href="Stylist.dc.html" style="position: relative; display: block; margin-top: 20px; height: 176px; box-sizing: border-box; padding: 20px; border-radius: 24px; background: ' + ROSE + '; color: ' + ROSE_INK + '; text-decoration: none; overflow: hidden">'
            + thread + f'<span style="position: relative; display: flex; flex-direction: column; height: 100%">'
            f'<span style="display: flex; align-items: center; gap: 10px"><b style="{UNB}; font-size: 22px; line-height: 26px">Нить</b><span style="width: 72px; height: 1px; background: rgba(253,247,249,.55)"></span></span>'
            + body +
            f'<span style="margin-top: auto; align-self: flex-start; height: 44px; padding: 0 18px; box-sizing: border-box; display: flex; align-items: center; border-radius: 12px; border: 1.5px solid {ROSE_INK}; font-size: 15px; font-weight: 600">{btn}</span></span></a>')

# ---------- ночная карточка знака
def stars_bg(w, h, glyph=True, glyph_size=None, seed=0):
    pts = [(0.12, 0.18), (0.86, 0.12), (0.72, 0.42), (0.2, 0.74), (0.5, 0.86), (0.93, 0.7), (0.36, 0.3)]
    dots = ''.join(f'<circle cx="{round(x * w)}" cy="{round(y * h)}" r="{1.4 if i % 3 else 2.2}" fill="{DOT}" opacity="{.9 if i % 2 else .6}"/>' for i, (x, y) in enumerate(pts))
    con = f'<polyline points="{round(.62*w)},{round(.2*h)} {round(.72*w)},{round(.42*h)} {round(.86*w)},{round(.5*h)} {round(.93*w)},{round(.7*h)}" fill="none" stroke="{CONST}" stroke-width="1"/>'
    gs = glyph_size or round(w * .6)
    gl = (f'<span aria-hidden="true" style="position: absolute; right: -{round(gs*.12)}px; top: 50%; transform: translateY(-50%); {SYM}; font-size: {gs}px; line-height: 1; color: {GLYPH_C}">{SC["glyph"]}&#xFE0E;</span>') if glyph else ''
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true" style="position: absolute; inset: 0">{dots}{con}</svg>{gl}'
def stars_card_empty():
    return ('<a href="StarsDate.dc.html" style="position: relative; display: block; margin-top: 20px; height: 200px; box-sizing: border-box; padding: 20px; border-radius: 24px; background: ' + NIGHT + '; color: ' + CREAM + '; text-decoration: none; overflow: hidden">'
            + stars_bg(342, 200, glyph=False)
            + f'<span style="position: relative; display: flex; flex-direction: column; height: 100%">'
            f'<span style="display: flex; align-items: center; gap: 10px"><b style="{UNB}; font-size: 22px; line-height: 26px">Звёзды</b><span style="flex: 1; height: 1px; background: {LINE_N}"></span></span>'
            f'<span style="margin-top: 10px; max-width: 250px; font-size: 15px; line-height: 21px; color: {CREAM}; text-wrap: pretty">Характер и вкус твоего знака: цвета, ткани, крой. Без прогнозов.</span>'
            f'<span style="margin-top: auto; align-self: flex-start; height: 44px; padding: 0 18px; box-sizing: border-box; display: flex; align-items: center; border-radius: 12px; border: 1.5px solid {CREAM}; font-size: 15px; font-weight: 600">Указать знак</span></span></a>')
def plane_items(keys, w, h, dark=True):
    bg = PLANE if dark else '#fdf7f9'
    return (f'<span style="display: flex; gap: 8px">' + ''.join(f'<span style="flex: 1; height: {h}px; display: flex; align-items: center; justify-content: center; padding: 8px; box-sizing: border-box; border-radius: 12px; background: {bg}"><img src="{K[k]}" alt="{NAMES[k]}" style="max-width: 100%; max-height: 100%; object-fit: contain"></span>' for k in keys) + '</span>')
def stars_card_done(peek=False):
    return ('<a href="StarsCard.dc.html" style="position: relative; display: block; margin-top: 20px; height: 380px; box-sizing: border-box; padding: 20px; border-radius: 24px; background: ' + NIGHT + '; color: ' + CREAM + '; text-decoration: none; overflow: hidden">'
            + stars_bg(342, 380, glyph=True, glyph_size=220)
            + f'<span style="position: relative; display: flex; flex-direction: column; height: 100%">'
            f'<span style="display: flex; align-items: center; gap: 10px"><span style="font-size: 13px; line-height: 17px; font-weight: 600; letter-spacing: .04em; color: {NMUTED}">ЗВЁЗДЫ</span><span style="flex: 1; height: 1px; background: {LINE_N}"></span></span>'
            f'<b style="margin-top: 10px; {UNB}; font-size: 28px; line-height: 32px">Скорпион</b>'
            f'<span style="margin-top: 2px; font-size: 14px; line-height: 18px; color: {NMUTED}">Венера в Весах</span>'
            f'<span style="margin-top: 10px; max-width: 240px; font-size: 15px; line-height: 21px; text-wrap: pretty">{SC["archetype"]}</span>'
            f'<span style="margin-top: 12px">{palette_dots(SC["palette"], 22, 6, "rgba(244,234,235,.4)")}</span>'
            f'<span style="margin-top: auto; display: flex; align-items: flex-end; justify-content: space-between; gap: 12px"><span style="flex: 1">{plane_items(["coat", "jeans", "sneakers"], 0, 72)}</span><span style="flex: none; font-size: 15px; font-weight: 600; white-space: nowrap">Открыть ›</span></span></span></a>')

# ---------- коллаж-мудборд (8 плиток, без букв; её вещи пэкшотами внутри)
def tile(left, top, w, h, src, fit='cover', pos='50% 50%', bg='#ece0e5', pad=0):
    return (f'<span style="position: absolute; left: {left}px; top: {top}px; width: {w}px; height: {h}px; border-radius: 10px; overflow: hidden; background: {bg}; display: flex; align-items: center; justify-content: center; padding: {pad}px; box-sizing: border-box">'
            f'<img src="{src}" alt="" style="{"width: 100%; height: 100%; object-fit: cover; object-position: " + pos if fit == "cover" else "max-width: 100%; max-height: 100%; object-fit: contain"}"></span>')
COLLAGE_TILES = [
    (0, 0, 160, 200, MI('space-city'), 'cover', '50% 40%'),
    (168, 0, 158, 120, MI('plant-camellia'), 'cover', '50% 50%'),
    (168, 128, 158, 72, K['coat'], 'contain', '', '#f4f1ec', 6),
    (0, 208, 100, 140, K['dress'], 'contain', '', '#f4f1ec', 6),
    (108, 208, 110, 140, MI('animal-pantera'), 'cover', '50% 30%'),
    (226, 208, 100, 140, K['bag'], 'contain', '', '#f4f1ec', 8),
    (0, 356, 160, 141, BOARD(2), 'cover', '50% 38%'),
    (168, 356, 158, 141, K['sneakers'], 'contain', '', '#f4f1ec', 10),
]
def collage(w=342, filled=None, skel=False, fly=()):
    # fly: плитки, которые сейчас прилетают (кадр анимации: крупнее, с наклоном и тенью, ещё не легли)
    s = w / 342
    out = []
    for i, tl in enumerate(COLLAGE_TILES):
        left, top, tw, th, src, fit, pos = tl[:7]; bg = tl[7] if len(tl) > 7 else '#ece0e5'; pad = tl[8] if len(tl) > 8 else 0
        L, T, W_, H_ = [round(v * s) for v in (left + 8, top + 8, tw, th)]
        if i in fly:
            out.append(tile(L, T, W_, H_, src, fit, pos, bg, round(pad * s)).replace('<span style="position: absolute;', '<span style="position: absolute; z-index: 5; transform: translate(-18px, -30px) scale(1.14) rotate(-7deg); opacity: .94; box-shadow: 0 18px 36px -14px rgba(44,42,38,.55);', 1))
            out.append(f'<span style="position: absolute; left: {L}px; top: {T}px; width: {W_}px; height: {H_}px; border-radius: 10px; box-sizing: border-box; border: 1.5px dashed #b3a1a9"></span>')
        elif skel and (filled is None or i not in filled):
            out.append(f'<span class="ob-pulse" style="position: absolute; left: {L}px; top: {T}px; width: {W_}px; height: {H_}px; border-radius: 10px; background: #ece0e5"></span>')
        else:
            out.append(tile(L, T, W_, H_, src, fit, pos, bg, round(pad * s)))
    return (f'<span style="position: relative; display: block; width: {w}px; height: {round(513 * s)}px; border-radius: 20px; overflow: hidden; background: #f4f1ec; box-shadow: inset 0 0 0 1px #e6d6dc">' + ''.join(out) + '</span>')

WORDS = ['Тихий шёлк', 'Собранная', 'Тёплый графит']
PAL = ['#F4F1EC', '#CEC8C2', '#686C70', '#393C40', '#64232E', '#B18C70']
def words_line(editable=True):
    e = '<a href="MoodWordsSheet.dc.html" style="margin-left: 10px; font-size: 14px; font-weight: 600; color: #9b3a57; text-decoration: none; white-space: nowrap">изменить</a>' if editable else ''
    return (f'<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 14px"><b style="font-size: 22px; line-height: 26px; font-weight: 700; text-wrap: balance">{" · ".join(WORDS)}</b>{e}</div>'
            f'<div style="margin-top: 8px">{palette_dots(PAL)}</div>')

# ---------- 10 · Стиль: пусто
def style_head(subt):
    return (f'<div style="display: flex; align-items: flex-end; justify-content: space-between; margin-top: 8px"><div><h1 style="margin: 0; {UNB}; font-size: 26px; line-height: 30px">Стиль</h1>'
            f'<p style="margin: 2px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">{subt}</p></div></div>')
def stack3():
    def b(n, rot, dx, dy, z, op):
        return f'<img src="{BOARD(n)}" alt="" aria-hidden="true" style="position: absolute; left: {dx}px; top: {dy}px; width: 120px; height: 180px; object-fit: cover; object-position: 50% 0; border-radius: 12px; transform: rotate({rot}deg); z-index: {z}; opacity: {op}; box-shadow: 0 2px 6px rgba(44,42,38,.06), 0 14px 30px -16px rgba(124,51,80,.35)">'
    return '<span aria-label="Три доски-направления" style="position: relative; flex: none; width: 150px; height: 192px">' + b(13, -7, 0, 6, 1, .9) + b(9, 4, 22, 4, 2, .95) + b(5, 0, 12, 0, 3, 1) + '</span>'
def mood_card_empty():
    # владелец 16.10: «мудборд надо сделать чем-то похожим» на карточку звёзд. Материал: бумага и фотографии досок,
    # справа веер из трёх досок, слева текст; та же сетка, что у ночной карточки (заголовок с линией, строка, кнопка)
    fan = ''.join(f'<img src="{BOARD(n)}" alt="" aria-hidden="true" style="position: absolute; left: {x}px; top: {y}px; width: 118px; height: 177px; object-fit: cover; object-position: 50% 0; border-radius: 10px; transform: rotate({r}deg); box-shadow: 0 10px 24px -12px rgba(44,42,38,.45)">'
                  for n, x, y, r in ((13, 196, 26, -9), (9, 232, 18, 2), (5, 266, 10, 11)))
    return ('<a href="MoodDeck.dc.html" style="position: relative; display: block; margin-top: 20px; height: 200px; box-sizing: border-box; padding: 20px; border-radius: 24px; background: ' + PAPER + '; color: #272128; text-decoration: none; overflow: hidden; box-shadow: inset 0 0 0 1px #e6d6dc">'
            + fan + f'<span aria-hidden="true" style="position: absolute; inset: 0; background: linear-gradient(90deg, {PAPER} 46%, rgba(243,238,231,.55) 68%, rgba(243,238,231,0) 100%)"></span>'
            f'<span style="position: relative; display: flex; flex-direction: column; height: 100%">'
            f'<span style="display: flex; align-items: center; gap: 10px"><b style="{UNB}; font-size: 22px; line-height: 26px">Мудборд</b><span style="width: 72px; height: 1px; background: #9b3a57"></span></span>'
            '<span style="margin-top: 10px; max-width: 190px; font-size: 15px; line-height: 21px; color: #272128; text-wrap: pretty">10 досок свайпом и пара вопросов. Коллаж из твоих вещей.</span>'
            '<span style="margin-top: auto; align-self: flex-start; height: 44px; padding: 0 18px; box-sizing: border-box; display: flex; align-items: center; border-radius: 12px; background: #232323; color: #ffffff; font-size: 15px; font-weight: 600">Собрать · 4 минуты</span></span></a>')
mood_empty = mood_card_empty()
save('Prisms', 'Стиль', [style_head('Из чего собираю образы'), mood_empty, stars_card_empty(), nit_card()], with_nav=True)
# 10а · собрано: коллаж на месте стопки, ночная карточка выросла и выглядывает из-под сгиба
mood_done = ('<div style="margin-top: 16px">' + collage(342) + '</div>' + words_line()
             + '<div style="display: flex; gap: 8px; margin-top: 12px">' + BTN(SHARE() + 'Поделиться', 'MoodShare.dc.html', dark=False, h=44).replace('height: 44px;', 'height: 44px; flex: 1;')
             + '<a href="MoodResult.dc.html" aria-label="Открыть мудборд" style="flex: none; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-weight: 700">›</a></div>')
save('StyleDone', 'Стиль: собрано', [style_head('Мудборд и знак учтены в образах'), mood_done, stars_card_done(), nit_card('Помню платье с пальто к выставке. На день рождения можно смелее: то же платье, но с сумкой.', 'Сегодня, 11:20')], with_nav=True)
# 10б · в процессе: бросила на 6-й доске
mood_progress = (mood_card_empty().replace('10 досок свайпом и пара вопросов. Коллаж из твоих вещей.', '6 из 10 досок просмотрено. Ответы сохранены.')
                 .replace('Собрать · 4 минуты', 'Продолжить · осталось 4')
                 .replace('<span style="margin-top: auto; align-self: flex-start;', '<span style="margin-top: 10px; display: flex; width: 190px; height: 4px; border-radius: 2px; background: #e6d6dc"><span style="width: 60%; border-radius: 2px; background: #a8425f"></span></span><span style="margin-top: auto; align-self: flex-start;'))
building = (mood_card_empty().replace('10 досок свайпом и пара вопросов. Коллаж из твоих вещей.', 'Собираю мудборд: 5 из 8 плиток. Пришлю, когда будет готов.')
            .replace('Собрать · 4 минуты', 'Смотреть сборку')
            .replace('<span style="margin-top: auto; align-self: flex-start;', '<span style="margin-top: 10px; display: flex; width: 190px; height: 4px; border-radius: 2px; background: #e6d6dc"><span class="ob-pulse" style="width: 62%; border-radius: 2px; background: #a8425f"></span></span><span style="margin-top: auto; align-self: flex-start;')
            .replace('href="MoodDeck.dc.html"', 'href="MoodBuild.dc.html"'))
save('StyleBuilding', 'Стиль: собираю', [style_head('Из чего собираю образы'), building, stars_card_empty(), nit_card()], with_nav=True)
save('StyleProgress', 'Стиль: не дошла до конца', [style_head('Из чего собираю образы'), mood_progress, stars_card_empty(), nit_card()], with_nav=True)

# ---------- M1 · доски свайпом (нынешняя колода), сверху растёт палитра
def pal_strip(n_filled, note):
    dots = ''.join(f'<span style="width: 14px; height: 14px; border-radius: 7px; background: {h}; box-shadow: 0 0 0 1px #fdf7f9"></span>' for h in PAL[:n_filled])
    empt = ''.join('<span style="width: 14px; height: 14px; border-radius: 7px; box-sizing: border-box; border: 1.5px dashed #b3a1a9"></span>' for _ in range(6 - n_filled))
    return (f'<div aria-label="Палитра собирается" style="display: flex; align-items: center; gap: 10px; margin-top: 10px"><span style="display: flex; gap: 5px">{dots}{empt}</span>'
            f'<span style="font-size: 13px; line-height: 17px; color: #6b5e64">{note}</span></div>')
def deck(front, back, stamp=None, drag=0):
    st = ''
    if stamp:
        own = stamp == 'МОЁ'
        st = (f'<span aria-hidden="true" style="position: absolute; {"left" if own else "right"}: 18px; top: 18px; padding: 4px 12px; border: 4px solid {"#9b3a57" if own else "#fdf7f9"}; border-radius: 10px; {UNB}; font-size: 26px; line-height: 30px; color: {"#fdf7f9" if own else "#fdf7f9"}; background: {"#9b3a57" if own else "transparent"}; transform: rotate({-11 if own else 11}deg)">{stamp}</span>')
    tr = f'transform: translateX({drag}px) rotate({drag / 14:.1f}deg);' if drag else ''
    return ('<div style="position: relative; margin-top: 12px; flex: 1; min-height: 0">'
            f'<img src="{BOARD(back)}" alt="" aria-hidden="true" style="position: absolute; left: 8px; right: 8px; top: 8px; width: calc(100% - 16px); height: calc(100% - 72px); object-fit: cover; object-position: 50% 0; border-radius: 24px; transform: scale(.96); opacity: .7">'
            f'<a href="MoodZoom.dc.html" aria-label="Увеличить доску" style="position: absolute; left: 0; right: 0; top: 0; bottom: 64px; border-radius: 24px; overflow: hidden; box-shadow: 0 2px 6px rgba(44,42,38,.06), 0 24px 50px -20px rgba(124,51,80,.28); background: #fdf7f9; {tr}">'
            f'<img src="{BOARD(front)}" alt="Доска «{PASS[front]["title"]}»" style="position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; object-position: 50% 0">{st}</a>'
            '<div style="position: absolute; left: 0; right: 0; bottom: 0; display: flex; align-items: center; justify-content: center; gap: 24px">'
            '<button type="button" aria-label="Не моё" style="width: 56px; height: 56px; border-radius: 28px; border: 1.5px solid #e6d6dc; background: #fdf7f9; display: flex; align-items: center; justify-content: center">' + XI() + '</button>'
            '<a href="MoodDeck.dc.html" style="height: 40px; padding: 0 16px; display: flex; align-items: center; border-radius: 999px; background: #ece0e5; color: #6b5e64; text-decoration: none; font-size: 14px; font-weight: 600">Пока не знаю</a>'
            '<button type="button" aria-label="Нравится" style="width: 56px; height: 56px; border-radius: 28px; border: 0; background: #9b3a57; display: flex; align-items: center; justify-content: center">' + HEART_W + '</button></div></div>')
save('MoodDeck', 'Мудборд: доски', [topbar('3 из 10'), h1('Что из этого твоё?'), sub('Вправо нравится, влево не моё. Тап увеличит доску.'), pal_strip(2, 'Пока вижу молочный и пудровый'), deck(4, 5)], root=MROOT, bg=wash(PAL[:2]))
save('MoodDeckStamp', 'Мудборд: тянет вправо', [topbar('7 из 10'), h1('Что из этого твоё?'), sub('Вправо нравится, влево не моё. Тап увеличит доску.'), pal_strip(4, 'Чёрный, бордо и кремовый'), deck(10, 11, 'МОЁ', 46)], root=MROOT, bg=wash(PAL[:4]))
# M1″ · доска крупно
zoom = (f'<div style="position: absolute; inset: 0; background: #141113; overflow: hidden"><img src="{BOARD(4)}" alt="Доска «Итальянская женственность» крупно" style="position: absolute; left: 0; top: 0; width: 390px; height: 585px; object-fit: cover; object-position: 50% 0; transform: scale(1.6); transform-origin: 30% 0"></div>'
        '<a href="MoodDeck.dc.html" aria-label="Закрыть" style="position: absolute; right: 16px; top: 54px; width: 48px; height: 48px; border-radius: 24px; background: rgba(253,247,249,.92); display: flex; align-items: center; justify-content: center">' + XI() + '</a>'
        '<span style="position: absolute; left: 0; right: 0; bottom: 34px; text-align: center; font-size: 13px; color: rgba(253,247,249,.8)">Щипок приближает</span>')
save('MoodZoom', 'Мудборд: доска крупно', [], root="position: relative; width: 390px; height: 844px; background: #141113; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden", extra=zoom)

# ---------- M2 · статус у понравившихся: один тап «Это я»
def seg(sel):
    out = []
    for i, t in enumerate(['Это я', 'Хочу так', 'Красиво']):
        on = i == sel
        st = 'background: #272128; color: #fdf7f9' if on else 'color: #272128'
        out.append(f'<button type="button" role="radio" aria-checked="{"true" if on else "false"}" style="flex: 1; height: 36px; padding: 0; border: 0; border-radius: 10px; background: transparent; {st}; font: inherit; font-size: 13px; font-weight: 600">{t}</button>')
    return '<div role="radiogroup" style="display: flex; gap: 2px; padding: 3px; border-radius: 12px; background: #ece0e5">' + ''.join(out) + '</div>'
def liked_row(n, sel, first=False):
    return (f'<div style="display: flex; align-items: center; gap: 12px; padding: 10px 0; {"" if first else "border-top: 1px solid #e6d6dc"}">'
            f'<img src="{BOARD(n)}" alt="" style="flex: none; width: 60px; height: 90px; border-radius: 10px; object-fit: cover; object-position: 50% 0">'
            f'<div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px"><b style="font-size: 15px; line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{PASS[n]["title"]}</b>{seg(sel)}</div></div>')
save('MoodStatus', 'Мудборд: что из этого ты', [topbar('Понравилось 4', 'Потом'), h1('Что из этого ты?'), sub('Одним тапом. «Красиво» стоит само, поправь только там, где это ты.'),
     '<div style="margin-top: 14px">' + liked_row(2, 0, True) + liked_row(4, 2) + liked_row(10, 1) + liked_row(11, 2) + '</div>',
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Дальше', 'MoodWords.dc.html') + '</div>'], root=MROOT, bg=wash(PAL[:4]))

# ---------- M3 + M4 · какая ты, чего не хочешь (один экран чипами)
def chips(items, sel=(), mt=10):
    out = []
    for i, t in enumerate(items):
        on = i in sel
        st = 'background: #232323; color: #fdf7f9' if on else 'background: #fdf7f9; color: #272128; box-shadow: inset 0 0 0 1px #e6d6dc'
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" style="height: 40px; padding: 0 14px; border: 0; border-radius: 13px; {st}; font: inherit; font-size: 14px; font-weight: 600">{t}</button>')
    return f'<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: {mt}px">' + ''.join(out) + '</div>'
def qhead(t, count=''):
    c = f'<span style="font-size: 13px; font-weight: 600; color: #6b5e64">{count}</span>' if count else ''
    return f'<div style="display: flex; align-items: baseline; justify-content: space-between; margin-top: 22px"><b style="font-size: 18px; line-height: 23px">{t}</b>{c}</div>'
save('MoodWords', 'Мудборд: какая ты', [topbar('Два вопроса', 'Потом'), h1('Какая ты?'), sub('Не про внешность. Про то, как хочется себя чувствовать.'),
     qhead('Выбери до трёх', '2 из 3'), chips(['Спокойная', 'Собранная', 'Тёплая', 'Дерзкая', 'Нежная', 'Свободная', 'Строгая', 'Игривая', 'Загадочная', 'Яркая'], (0, 1)),
     qhead('Чего точно не хочешь'), chips(['Мини', 'Стразы', 'Неон', 'Рюши', 'Оверсайз', 'Каблуки', 'Принты', 'Ничего из этого'], (1, 2)),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Дальше', 'MoodColors.dc.html') + '</div>'], root=MROOT, bg=wash(PAL[:4]))

# ---------- M6 · цвета (сетка 4×4, до трёх)
SW = ['#F4F1EC', '#E9C8C7', '#CEC8C2', '#B18C70', '#686C70', '#393C40', '#18191B', '#64232E', '#A81520', '#15243C', '#4269C5', '#7994A7', '#85866B', '#C49B56', '#E5A6C3', '#D7E65A']
SW_NAMES = ['Молочный', 'Пудровый', 'Серо-бежевый', 'Кэмел', 'Графит', 'Угольный', 'Чёрный', 'Бордо', 'Красный', 'Тёмно-синий', 'Синий', 'Серо-голубой', 'Шалфей', 'Горчичный', 'Розовый', 'Лайм']
def color_fan(sel):
    # веер образцов, как у колориста: 16 полос вокруг нижней точки, выбранные выдвинуты и обведены
    n = len(SW); cx, pivot = 195, 372
    out = []
    for i, h in enumerate(SW):
        ang = -54 + i * (108 / (n - 1))
        on = i in sel
        light = h.upper() in ('#F4F1EC', '#E9C8C7', '#CEC8C2', '#E5A6C3', '#D7E65A')
        lift = ' translateY(-34px)' if on else ''
        ring = f'box-shadow: 0 0 0 2px #fdf7f9, 0 0 0 4px {"#272128" if light else "#a8425f"}, 0 16px 28px -14px rgba(44,42,38,.55);' if on else 'box-shadow: 0 10px 22px -14px rgba(44,42,38,.5);'
        z = 60 + i if on else 20 + i
        chk = f'<span style="position: absolute; left: 50%; top: 10px; margin-left: -11px; width: 22px; height: 22px; border-radius: 11px; background: {"#232323" if light else "#fdf7f9"}; display: flex; align-items: center; justify-content: center; transform: rotate({-ang:.1f}deg)">{CHECK if light else CHECK.replace("#ffffff", "#272128")}</span>' if on else ''
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" aria-label="{SW_NAMES[i]}" style="position: absolute; left: {cx - 38}px; top: {pivot - 190}px; width: 76px; height: 190px; padding: 0; border: 0; border-radius: 10px; background: {h}; transform-origin: 50% 100%; transform: rotate({ang:.1f}deg){lift}; z-index: {z}; {ring}">{chk}</button>')
    return '<div role="group" aria-label="Цвета веером" style="position: relative; height: 384px; margin: 0 -24px; overflow: visible">' + ''.join(out) + '</div>'
def chosen(sel):
    return ('<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 2px">' + ''.join(f'<span style="display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 6px 0 10px; border-radius: 999px; background: #fdf7f9; box-shadow: inset 0 0 0 1px #e6d6dc; font-size: 14px; font-weight: 600"><span style="width: 14px; height: 14px; border-radius: 7px; background: {SW[i]}; box-shadow: 0 0 0 1px #e6d6dc"></span>{SW_NAMES[i]}<span aria-label="Убрать" style="width: 24px; height: 24px; border-radius: 12px; display: flex; align-items: center; justify-content: center; color: #6b5e64">×</span></span>' for i in sel) + '</div>')
def swatches(sel):
    out = []
    for i, h in enumerate(SW):
        on = i in sel
        light = h.upper() in ('#F4F1EC', '#E9C8C7', '#CEC8C2', '#E5A6C3', '#D7E65A')
        ring = f'box-shadow: 0 0 0 2px #fdf7f9, 0 0 0 4px {"#272128" if light else "#a8425f"};' if on else ''
        chk = f'<span style="position: absolute; right: 6px; top: 6px; width: 22px; height: 22px; border-radius: 11px; background: #232323; display: flex; align-items: center; justify-content: center">{CHECK}</span>' if on else ''
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" aria-label="Цвет {i + 1}" style="position: relative; height: 72px; padding: 0; border: 0; border-radius: 16px; background: {h}; {ring}">{chk}</button>')
    return '<div style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 16px">' + ''.join(out) + '</div>'
save('MoodColors', 'Мудборд: цвета', [topbar('Цвета', 'Пропустить'), h1('Какие цвета твои?'), sub('Вытяни до трёх из веера. Графит и бордо уже вижу по сохранённому.'), color_fan((0, 5, 7)), chosen((0, 5, 7)),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Дальше', 'MoodAnimal.dc.html') + '</div>'], root=MROOT, bg=wash(PAL[:5]))

# ---------- M7 · животное (сетка 3×4)
ANIMALS = [('lisa', 'Лиса'), ('pantera', 'Пантера'), ('lebed', 'Лебедь'), ('koshka', 'Кошка'), ('rys', 'Рысь'), ('kosulya', 'Косуля'), ('loshad', 'Лошадь'), ('voron', 'Ворон'), ('sokol', 'Сокол'), ('vydra', 'Выдра'), ('lev', 'Лев'), ('delfin', 'Дельфин')]
def animal_grid(sel):
    out = []
    for i, (k, n) in enumerate(ANIMALS):
        on = i == sel
        ring = 'box-shadow: 0 0 0 2px #a8425f;' if on else ''
        chk = f'<span style="position: absolute; right: 6px; top: 6px; width: 22px; height: 22px; border-radius: 11px; background: #232323; display: flex; align-items: center; justify-content: center">{CHECK}</span>' if on else ''
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" style="display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 0; border: 0; background: transparent; font: inherit">'
                   f'<span style="position: relative; display: block; width: 100%; aspect-ratio: 1; border-radius: 16px; overflow: hidden; {ring}"><img src="{MI("animal-" + k)}" alt="" style="width: 100%; height: 100%; object-fit: cover">{chk}</span>'
                   f'<span style="font-size: 13px; line-height: 16px; font-weight: {700 if on else 500}; color: #272128">{n}</span></button>')
    return '<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px 12px; margin-top: 14px">' + ''.join(out) + '</div>'
save('MoodAnimal', 'Мудборд: животное', [topbar('Последний вопрос', 'Пропустить'), h1('Какое животное про тебя?'), sub('Одно. Не думай долго.'), animal_grid(1),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Собрать мудборд', 'MoodBuild.dc.html') + '</div>'], root=MROOT, bg=wash(PAL))

# ---------- M10 · сборка: плитки проявляются по одной
status_line = lambda t: f'<div style="display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 14px; font-size: 15px; line-height: 20px; font-weight: 600; color: #6b5e64"><span class="ob-pulse" aria-hidden="true" style="width: 8px; height: 8px; border-radius: 4px; background: #a8425f"></span>{t}</div>'
save('MoodBuild', 'Мудборд: собираю', [topbar('', 'Потом', 'Prisms.dc.html'), h1('Собираю твой мудборд', 0), sub('Минута. Можно уйти, пришлю, когда будет готов.'),
     '<div style="margin-top: 16px">' + collage(342, filled={0, 1, 3}, skel=True, fly=(4,)) + '</div>', status_line('Пантера из твоего ответа · 4 из 8')], root=MROOT, bg=wash(PAL))
save('MoodBuildLong', 'Мудборд: дольше обычного', [topbar('', 'Потом', 'Prisms.dc.html'), h1('Собираю твой мудборд', 0), sub('Дольше обычного. Коллаж дождётся тебя, пришлю пуш.'),
     '<div style="margin-top: 16px">' + collage(342, filled={0, 1, 3, 4, 6}, skel=True) + '</div>', status_line('Подбираю плитки · 5 из 8'),
     '<div style="margin-top: 14px">' + BTN('Закрыть, пришли пуш', 'Prisms.dc.html', dark=False, h=48) + '</div>'], root=MROOT, bg=wash(PAL))

# ---------- M11 · результат
R_TOP = [topbar('Твой мудборд', 'Готово', 'StyleDone.dc.html'), '<div style="margin-top: 4px">' + collage(342) + '</div>', words_line()]
R_ACTIONS = ('<div style="display: grid; grid-template-columns: 1fr 1.6fr; gap: 10px; margin-top: 16px">' + BTN('Не очень', 'MoodMeh.dc.html', dark=False) + BTN(HEART_W + 'Нравится', 'StyleDone.dc.html') + '</div>'
             '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 10px">' + BTN(ic('cam', 18, '#272128') + 'Своё фото', 'MoodPhoto.dc.html', dark=False, h=48) + BTN(SHARE() + 'Поделиться', 'MoodShare.dc.html', dark=False, h=48) + '</div>')
save('MoodResult', 'Мудборд: результат', R_TOP + [R_ACTIONS], root=MROOT, bg=wash(PAL))
# результат прокручен: уточнить, пересобрать
def refine_row(t, s, href, first=False):
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; min-height: 56px; padding: 0 14px; {"" if first else "border-top: 1px solid #e6d6dc;"} text-decoration: none; color: #272128">'
            f'<span style="flex: 1; display: flex; flex-direction: column"><span style="font-size: 15px; line-height: 20px; font-weight: 600">{t}</span><span style="font-size: 13px; line-height: 17px; color: #6b5e64">{s}</span></span>{CHEV}</a>')
refine = ('<b style="display: block; margin-top: 24px; font-size: 18px; line-height: 23px">Уточнить</b><p style="margin: 4px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">По желанию. Каждый ответ делает коллаж точнее.</p>'
          '<div style="margin-top: 10px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden">'
          + refine_row('Ещё 4 доски', 'Минута свайпов', 'MoodDeck.dc.html', True) + refine_row('Растение', 'Какое про тебя', 'MoodAnimal.dc.html') + refine_row('Место', 'Где тебе хорошо', 'MoodAnimal.dc.html') + refine_row('Своя фраза', 'Предмет, место, запах', 'MoodResult.dc.html') + '</div>'
          '<div style="display: flex; justify-content: center; margin-top: 16px"><a href="MoodBuild.dc.html" style="display: flex; align-items: center; min-height: 44px; font-size: 14px; font-weight: 600; color: #6b5e64; text-decoration: none">Пересобрать</a></div>'
          '<p style="margin: 4px 0 0; text-align: center; font-size: 12px; line-height: 16px; color: #6b5e64">Плитки создаёт нейросеть по твоим ответам и вещам</p>')
save('MoodResultBottom', 'Мудборд: результат, внизу', ['<div style="flex: none; display: flex; flex-direction: column; margin-top: -330px">' + '\n'.join(R_TOP + [R_ACTIONS, refine]) + '</div>'], root=MROOT, bg=wash(PAL))
# M11а · «Не очень»
def sheet(title, body, dark=False):
    # dark: ночная бумага рубрики канала (звёзды), с точками и созвездием позади
    bg, fg, handle = (NIGHT, CREAM, 'rgba(244,234,235,.3)') if dark else ('#fdf7f9', '#272128', '#d8c9cf')
    night = ('<span aria-hidden="true" style="position: absolute; inset: 0; border-radius: 24px 24px 0 0; overflow: hidden">' + stars_bg(390, 560, glyph=False) + '</span>') if dark else ''
    return ('<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.6)"></div>'
            f'<section role="dialog" aria-label="{title}" style="position: absolute; left: 0; right: 0; bottom: 0; z-index: 21; padding: 10px 24px 34px; background: {bg}; color: {fg}; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">' + night +
            f'<span aria-hidden="true" style="position: relative; align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: {handle}"></span>'
            f'<div style="position: relative; display: flex; flex-direction: column"><b style="font-size: 20px; line-height: 26px">{title}</b>' + body + '</div></section>')
meh = sheet('Что не так?', chips(['Не мои цвета', 'Не моё настроение', 'Как у всех', 'Не мои вещи', 'Другое'], (1,), 14) + '<div style="margin-top: 16px">' + BTN('Пересобрать с учётом', 'MoodBuild.dc.html') + '</div>')
save('MoodMeh', 'Мудборд: не очень', R_TOP + [R_ACTIONS], root=MROOT, extra=meh, bg=wash(PAL))
# M11б · замена слова
def word_opts(items, sel):
    return chips(items, (sel,), 14)
wsheet = sheet('Вместо «Собранная»', '<p style="margin: 4px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">Слова из твоих досок. Или своё.</p>' + word_opts(['Собранная', 'Уверенная', 'Спокойная сила', 'Без лишнего', 'Строгая нежность', 'Своё слово…'], 0)
               + '<div style="margin-top: 16px">' + BTN('Готово', 'MoodResult.dc.html') + '</div>')
save('MoodWordsSheet', 'Мудборд: заменить слово', R_TOP + [R_ACTIONS], root=MROOT, extra=wsheet, bg=wash(PAL))
# M11в · своё фото: вклеивается локально
HER = '/_blob/abc6db1bb16956ee6dedeeb31dccce26'
psheet = sheet('Своё фото в коллаж', f'<p style="margin: 6px 0 0; font-size: 15px; line-height: 21px">Фото остаётся у тебя на телефоне, мы его не загружаем. Оно встанет в свободную плитку.</p>'
               f'<img src="{HER}" alt="" style="align-self: center; margin-top: 14px; width: 120px; height: 160px; border-radius: 14px; object-fit: cover; object-position: 50% 0">'
               '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 16px">' + BTN('Снять', 'MoodResult.dc.html', h=52) + BTN('Из галереи', 'MoodResult.dc.html', dark=False, h=52) + '</div>')
save('MoodPhoto', 'Мудборд: своё фото', R_TOP + [R_ACTIONS], root=MROOT, extra=psheet, bg=wash(PAL))
# шеринг: файл 2:3 с вордмарком и пометкой
share_prev = ('<div style="position: relative; margin-top: 14px; width: 262px; align-self: center; border-radius: 16px; overflow: hidden; background: #f4f1ec; box-shadow: 0 2px 6px rgba(44,42,38,.06), 0 24px 50px -20px rgba(124,51,80,.28)">' + collage(262)
              + f'<div style="display: flex; align-items: center; justify-content: space-between; padding: 10px 12px 12px; background: #fdf7f9"><span style="{UNB}; font-size: 13px; line-height: 16px; max-width: 170px">{" · ".join(WORDS)}</span><span style="display: flex; flex-direction: column; align-items: flex-end"><b style="{UNB}; font-size: 13px">SWAP</b><span style="font-size: 9px; color: #6b5e64">создано нейросетью</span></span></div></div>')
save('MoodShare', 'Мудборд: поделиться', [topbar('', 'Закрыть', 'MoodResult.dc.html'), h1('Поделиться мудбордом', 0), sub('Картинка без твоих данных: слова, коллаж и знак SWAP.'), share_prev,
     '<div style="margin-top: auto; padding-top: 12px">' + BTN(SHARE('#ffffff') + 'Поделиться', 'MoodResult.dc.html') + '</div>'], root=MROOT, bg=wash(PAL))

def nbtn(t, href, glass=True):
    st = f'background: rgba(244,234,235,.14); color: {CREAM}; box-shadow: inset 0 0 0 1px rgba(244,234,235,.35)' if glass else f'background: {CREAM}; color: {NIGHT}'
    return f'<a href="{href}" style="height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 13px; text-decoration: none; font-size: 16px; font-weight: 600; {st}">{t}</a>'
# ---------- Z1 · шторка «Когда у тебя день рождения?»: две рулетки с живой строкой знака, год третьей
def ruler(label, vals, sel_i, unit='', w=342, step=44):
    # рулетка на ночи: выбранное кремовым с малиновой риской, остальное приглушённое
    cx = w // 2
    ticks = []
    for i, v in enumerate(vals):
        x = cx + (i - sel_i) * step
        if -20 < x < w + 20:
            on = i == sel_i
            ticks.append(f'<span style="position: absolute; left: {x}px; top: 0; transform: translateX(-50%); display: flex; flex-direction: column; align-items: center; gap: 4px"><span style="width: 1.5px; height: {14 if on else 8}px; background: {LINE_N if on else CONST}"></span>'
                         f'<span style="{UNB if on else ""}; font-size: {20 if on else 14}px; line-height: 24px; color: {CREAM if on else NMUTED}; white-space: nowrap">{v}</span></span>')
    return (f'<div role="slider" aria-label="{label}" aria-valuetext="{vals[sel_i]}" style="position: relative; height: 56px; margin-top: 8px; overflow: hidden">' + ''.join(ticks) +
            f'<span aria-hidden="true" style="position: absolute; left: 0; top: 0; bottom: 0; width: 56px; background: linear-gradient(90deg, {NIGHT}, rgba(28,27,54,0))"></span>'
            f'<span aria-hidden="true" style="position: absolute; right: 0; top: 0; bottom: 0; width: 56px; background: linear-gradient(270deg, {NIGHT}, rgba(28,27,54,0))"></span></div>')
MONTHS = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
YEARS = ['не указывать'] + [str(y) for y in range(2008, 1950, -1)]
def night_top(right_t, right_href, back='Prisms.dc.html'):
    return (f'<div style="position: relative; display: flex; align-items: center; justify-content: space-between; margin-top: 4px; min-height: 44px"><a href="{back}" aria-label="Назад" style="width: 44px; height: 44px; margin-left: -10px; display: flex; align-items: center; justify-content: center; color: {CREAM}">{BACK}</a>'
            f'<a href="{right_href}" style="display: flex; align-items: center; min-height: 44px; font-size: 14px; font-weight: 600; color: {NMUTED}; text-decoration: none">{right_t}</a></div>')
NIGHT_BG = '<div aria-hidden="true" style="position: absolute; inset: 0; overflow: hidden">' + stars_bg(390, 844, glyph=False) + '</div>'
def nh1(t): return f'<h1 style="position: relative; margin: 12px 0 0; {UNB}; font-size: 28px; line-height: 32px; color: {CREAM}">{t}</h1>'
def nsub(t): return f'<p style="position: relative; margin: 8px 0 0; font-size: 15px; line-height: 21px; color: {NMUTED}; text-wrap: pretty">{t}</p>'
# Z1 · экран «Когда у тебя день рождения?» (владелец 16.10: не шторкой, отдельным экраном, как у мудборда)
def date_screen(sign_line, year_sel=0):
    return [night_top('Не сейчас', 'Prisms.dc.html'), nh1('Когда у тебя день рождения?'), nsub('Необязательно. Чтобы собрать образы в духе твоего знака.'),
            '<div style="position: relative; margin-top: 10px">' + ruler('День', [str(d) for d in range(1, 32)], 1) + ruler('Месяц', MONTHS, 10, step=60) + ruler('Год, только для Венеры', YEARS, year_sel, step=96) + '</div>',
            f'<div style="position: relative; display: flex; align-items: center; gap: 10px; margin-top: 18px; min-height: 32px; font-size: 20px; line-height: 26px; font-weight: 700; color: {DOT}"><span style="{SYM}; font-size: 26px">{SC["glyph"]}&#xFE0E;</span>{sign_line}</div>',
            f'<p style="position: relative; margin: 12px 0 0; font-size: 13px; line-height: 18px; color: {NMUTED}">Дату используем только для расчёта знаков. Удалить можно в «Данных и приватности».</p>',
            f'<a href="StarsSigns.dc.html" style="position: relative; display: flex; align-items: center; min-height: 44px; margin-top: 2px; font-size: 14px; font-weight: 600; color: {CREAM}; text-decoration: none">Знаю знак, выберу сама ›</a>',
            '<div style="position: relative; margin-top: auto; padding-top: 12px">' + nbtn('Готово', 'StarsCard.dc.html', glass=False) + '</div>']
save('StarsDate', 'Звёзды: день рождения', date_screen('Скорпион · с 23 октября по 21 ноября'), root=NROOT, bg=NIGHT_BG)
save('StarsDateYear', 'Звёзды: с годом', date_screen('Скорпион · Венера в Весах', year_sel=12), root=NROOT, bg=NIGHT_BG)
# Z1а · экран «Твой знак»: сетка 12 знаков
def signs_grid(sel='scorpio'):
    out = []
    for k, s_ in ZOD.items():
        on = k == sel
        st = f'background: {CREAM}; color: {NIGHT}' if on else f'background: {PLANE}; color: {CREAM}; box-shadow: inset 0 0 0 1px rgba(244,234,235,.18)'
        out.append(f'<button type="button" role="radio" aria-checked="{"true" if on else "false"}" style="height: 84px; padding: 0; border: 0; border-radius: 16px; {st}; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; font: inherit">'
                   f'<span style="{SYM}; font-size: 26px; line-height: 28px">{s_["glyph"]}&#xFE0E;</span><span style="font-size: 13px; line-height: 16px; font-weight: 600">{s_["name"]}</span></button>')
    return '<div role="radiogroup" style="position: relative; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 18px">' + ''.join(out) + '</div>'
save('StarsSigns', 'Звёзды: твой знак', [night_top('Не сейчас', 'Prisms.dc.html', back='StarsDate.dc.html'), nh1('Твой знак'), nsub('Без даты посчитаю только Солнце. Венера появится, если укажешь дату с годом.'), signs_grid(),
     '<div style="position: relative; margin-top: auto; padding-top: 12px">' + nbtn('Готово', 'StarsCard.dc.html', glass=False) + '</div>'], root=NROOT, bg=NIGHT_BG)
# Z1″ · экран «Венера на границе»
boundary = ('<div style="position: relative; display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 20px">'
            + ''.join(f'<a href="StarsCard.dc.html" style="display: flex; flex-direction: column; gap: 8px; padding: 16px; box-sizing: border-box; border-radius: 18px; background: {PLANE}; box-shadow: inset 0 0 0 1px rgba(244,234,235,.18); text-decoration: none; color: {CREAM}"><span style="{SYM}; font-size: 30px; line-height: 32px">{ZOD[k]["glyph"]}&#xFE0E;</span><b style="font-size: 17px; line-height: 22px">Венера в {n}</b><span style="font-size: 13px; line-height: 18px; color: {NMUTED}">{d}</span></a>'
                      for k, n, d in (('libra', 'Весах', 'Пропорции и красивые ткани: клёш, атлас, кружево'), ('scorpio', 'Скорпионе', 'Чёткий силуэт, бархат и кожа, тёмные тона'))) + '</div>')
save('StarsBoundary', 'Звёзды: Венера на границе', [night_top('Пропустить', 'StarsCard.dc.html', back='StarsDate.dc.html'), nh1('Венера на границе'), nsub('В твой день Венера переходила из Весов в Скорпиона. Без времени рождения точнее не скажу, выбери, что ближе.'), boundary,
     f'<p style="position: relative; margin: auto 0 0; padding-top: 12px; font-size: 13px; line-height: 18px; color: {NMUTED}; text-align: center">Поменять можно в любой момент в карте знака</p>'], root=NROOT, bg=NIGHT_BG)

# ---------- «Уточнить» после результата (та же грамматика, что животное)
PLANTS_ = [('anemone', 'Анемон'), ('poppy', 'Мак'), ('iris', 'Ирис'), ('camellia', 'Камелия'), ('ranunculus', 'Ранункулюс'), ('magnolia', 'Магнолия'), ('protea', 'Протея'), ('dahlia', 'Георгин'), ('clematis', 'Клематис'), ('hellebore', 'Морозник')]
SPACES_ = [('city', 'Город'), ('home', 'Дом'), ('forest', 'Лес'), ('mountains', 'Горы'), ('water', 'Вода'), ('open', 'Простор')]
def pic_grid(items, prefix, sel, cols=3, ratio='4 / 3'):
    out = []
    for i, (k, n) in enumerate(items):
        on = i in sel
        ring = 'box-shadow: 0 0 0 2px #a8425f;' if on else ''
        chk = f'<span style="position: absolute; right: 6px; top: 6px; width: 22px; height: 22px; border-radius: 11px; background: #232323; display: flex; align-items: center; justify-content: center">{CHECK}</span>' if on else ''
        out.append(f'<button type="button" aria-pressed="{"true" if on else "false"}" style="display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 0; border: 0; background: transparent; font: inherit">'
                   f'<span style="position: relative; display: block; width: 100%; aspect-ratio: {ratio}; border-radius: 16px; overflow: hidden; {ring}"><img src="{MI(prefix + k)}" alt="" style="width: 100%; height: 100%; object-fit: cover">{chk}</span>'
                   f'<span style="font-size: 13px; line-height: 16px; font-weight: {700 if on else 500}; color: #272128">{n}</span></button>')
    return f'<div style="display: grid; grid-template-columns: repeat({cols}, minmax(0, 1fr)); gap: 10px 12px; margin-top: 14px">' + ''.join(out) + '</div>'
save('MoodPlant', 'Уточнить: растение', [topbar('Уточнить', 'Пропустить', 'MoodResultBottom.dc.html'), h1('Какое растение про тебя?'), sub('Одно. Пойдёт в коллаж рядом с пантерой.'), pic_grid(PLANTS_, 'plant-', (3,), ratio='1 / 1'),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Пересобрать', 'MoodBuild.dc.html') + '</div>'], root=MROOT, bg=wash(PAL))
save('MoodPlace', 'Уточнить: место', [topbar('Уточнить', 'Пропустить', 'MoodResultBottom.dc.html'), h1('Где тебе хорошо?'), sub('Одно или два. Это свет и фон коллажа.'), pic_grid(SPACES_, 'space-', (0, 1), cols=2),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Пересобрать', 'MoodBuild.dc.html') + '</div>'], root=MROOT, bg=wash(PAL))
phrase = ('<div style="margin-top: 16px; min-height: 120px; box-sizing: border-box; padding: 14px 16px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; font-size: 16px; line-height: 22px; color: #6b5e64">Предмет, место, запах, звук…</div>'
          '<p style="margin: 10px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Одна ассоциация, которая точно твоя. Без личного: Нить и коллаж видят только слова про стиль.</p>')
save('MoodPhrase', 'Уточнить: своя фраза', [topbar('Уточнить', 'Пропустить', 'MoodResultBottom.dc.html'), h1('Если одной фразой'), sub('Центр коллажа. Можно голосом, можно текстом.'), phrase,
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Пересобрать', 'MoodBuild.dc.html') + '</div>'], root=MROOT, bg=wash(PAL))
# 10г · «Что учитываю в образах» внизу вкладки
def fact(t, v, href=None, first=False):
    e = f'<a href="{href}" style="margin-left: auto; font-size: 14px; font-weight: 600; color: #9b3a57; text-decoration: none; white-space: nowrap">изменить</a>' if href else ''
    return (f'<div style="display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 14px; {"" if first else "border-top: 1px solid #e6d6dc;"}">'
            f'<span style="flex: none; width: 92px; font-size: 13px; line-height: 17px; font-weight: 600; color: #6b5e64">{t}</span><span style="font-size: 15px; line-height: 20px">{v}</span>{e}</div>')
factors = ('<b style="display: block; margin-top: 24px; font-size: 18px; line-height: 23px">Что учитываю в образах</b>'
           '<div style="margin-top: 10px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden">'
           + fact('Палитра', palette_dots(PAL + [SC['palette'][2]], 18, 5), first=True) + fact('Мудборд', ' · '.join(WORDS), 'MoodWordsSheet.dc.html') + fact('Знак', 'Скорпион, Венера в Весах', 'StarsDate.dc.html')
           + fact('Не предлагаю', 'мини, стразы, неон', 'MoodWords.dc.html') + fact('Магазины', 'графит и бордо по сохранённому') + '</div>'
           '<p style="margin: 8px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Образ на сегодня и Нить берут это отсюда. Поменяла здесь, изменится с завтрашнего утра.</p>')
save('StyleDoneBottom', 'Стиль: что учитываю', ['<div style="flex: none; display: flex; flex-direction: column; margin-top: -1000px">' + '\n'.join([style_head('Мудборд и знак учтены в образах'), mood_done, stars_card_done(), nit_card('Помню платье с пальто к выставке. На день рождения можно смелее: то же платье, но с сумкой.', 'Сегодня, 11:20'), factors]) + '</div>'], with_nav=True)
# Z4 · шеринг карты знака: файл 2:3 без её данных
share_night = (f'<div style="position: relative; margin-top: 14px; width: 262px; height: 393px; align-self: center; border-radius: 16px; overflow: hidden; background: {NIGHT}; color: {CREAM}; box-shadow: 0 24px 50px -20px rgba(0,0,0,.6)">' + stars_bg(262, 393, glyph=True, glyph_size=190) +
               f'<div style="position: relative; display: flex; flex-direction: column; height: 100%; padding: 16px; box-sizing: border-box">'
               f'<span style="font-size: 10px; line-height: 14px; font-weight: 600; letter-spacing: .04em; color: {NMUTED}">ЗВЁЗДЫ · О ВКУСЕ, НЕ ПРОГНОЗ</span>'
               f'<b style="margin-top: 8px; {UNB}; font-size: 24px; line-height: 28px">Скорпион</b><span style="font-size: 12px; color: {NMUTED}">Венера в Весах</span>'
               f'<span style="margin-top: 8px; font-size: 12px; line-height: 17px">{SC["archetype"]}</span>'
               f'<span style="margin-top: 10px">{palette_dots(SC["palette"], 16, 4, "rgba(244,234,235,.4)")}</span>'
               f'<span style="margin-top: auto; display: flex; align-items: flex-end; justify-content: space-between"><span style="flex: 1">{plane_items(["coat", "jeans", "sneakers"], 0, 54)}</span></span>'
               f'<span style="margin-top: 10px; display: flex; justify-content: space-between; align-items: baseline"><b style="{UNB}; font-size: 12px">SWAP</b><span style="font-size: 9px; color: {NMUTED}">образ по знаку</span></span></div></div>')
save('StarsShare', 'Звёзды: поделиться картой', [night_top('Закрыть', 'StarsCard.dc.html', back='StarsCard.dc.html'), nh1('Поделиться картой знака'), nsub('Картинка без твоих данных: знак, вкус, палитра и вещи.'), share_night,
     '<div style="position: relative; margin-top: auto; padding-top: 12px">' + nbtn(SHARE(NIGHT) + 'Поделиться', 'StarsCard.dc.html', glass=False) + '</div>'], root=NROOT, bg=NIGHT_BG)

# ---------- Z2 · карта знака на весь экран (ночь)
def nplane(keys, own=(), h=112):
    out = []
    for k in keys:
        ring = f'box-shadow: inset 0 0 0 1.5px {CREAM};' if k in own else ''
        tag = f'<span style="position: absolute; left: 6px; top: 6px; padding: 1px 6px; border-radius: 999px; background: {CREAM}; color: {NIGHT}; font-size: 10px; line-height: 14px; font-weight: 700">Твоя</span>' if k in own else ''
        out.append(f'<span style="position: relative; flex: 1; height: {h}px; display: flex; align-items: center; justify-content: center; padding: 10px; box-sizing: border-box; border-radius: 14px; background: {PLANE}; {ring}"><img src="{K[k]}" alt="{NAMES[k]}" style="max-width: 100%; max-height: 100%; object-fit: contain">{tag}</span>')
    return '<div style="display: flex; gap: 8px; margin-top: 10px">' + ''.join(out) + '</div>'
need_n = (f'<a href="FeedQuery.dc.html" style="position: relative; display: flex; align-items: center; gap: 12px; margin-top: 10px; min-height: 56px; padding: 8px 12px; box-sizing: border-box; border-radius: 14px; background: {PLANE}; text-decoration: none; color: {CREAM}">'
          f'<span style="flex: none; width: 32px; height: 40px; box-sizing: border-box; border: 1.5px dashed {NMUTED}; border-radius: 6px"></span>'
          f'<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px">Не хватает кожаной юбки</b><span style="font-size: 13px; line-height: 17px; color: {NMUTED}">Есть в магазинах-партнёрах</span></span>{ic("chev", 18, NMUTED, 2)}</a>')
star_card = ('<div style="position: absolute; inset: 0; overflow: hidden">' + stars_bg(390, 844, glyph=True, glyph_size=300).replace('top: 50%; transform: translateY(-50%)', 'top: 130px') + '</div>'
             f'<div style="position: relative; display: flex; align-items: center; justify-content: space-between; margin-top: 4px; min-height: 44px"><a href="StyleDone.dc.html" aria-label="Назад" style="width: 44px; height: 44px; margin-left: -10px; display: flex; align-items: center; justify-content: center; color: {CREAM}">{BACK}</a>'
             f'<a href="StarsDate.dc.html" style="display: flex; align-items: center; min-height: 44px; font-size: 14px; font-weight: 600; color: {NMUTED}; text-decoration: none">Изменить дату</a></div>'
             f'<div style="position: relative; display: flex; align-items: center; gap: 10px; margin-top: 8px"><span style="font-size: 13px; line-height: 17px; font-weight: 600; letter-spacing: .04em; color: {NMUTED}">ЗВЁЗДЫ · О ВКУСЕ, НЕ ПРОГНОЗ</span><span style="flex: 1; height: 1px; background: {LINE_N}"></span></div>'
             f'<h1 style="position: relative; margin: 14px 0 0; {UNB}; font-size: 32px; line-height: 36px">Скорпион</h1>'
             f'<p style="position: relative; margin: 2px 0 0; font-size: 15px; line-height: 20px; color: {NMUTED}">С 23 октября по 21 ноября · Венера в Весах</p>'
             f'<p style="position: relative; margin: 14px 0 0; max-width: 300px; font-size: 16px; line-height: 23px; text-wrap: pretty">{SC["archetype"]}</p>'
             f'<p style="position: relative; margin: 10px 0 0; font-size: 14px; line-height: 20px; color: {NMUTED}">Венера в Весах добавляет пропорции и красивые ткани: атлас, кружево, клёш.</p>'
             f'<div style="position: relative; display: flex; align-items: center; gap: 10px; margin-top: 14px">{palette_dots(SC["palette"], 24, 6, "rgba(244,234,235,.4)")}<span style="font-size: 13px; color: {NMUTED}">чёрный, бордо, тёмно-синий</span></div>'
             f'<b style="position: relative; display: block; margin-top: 20px; font-size: 16px; line-height: 21px">Из твоего, как любит Скорпион</b>'
             + nplane(['coat', 'jeans', 'sneakers'], own=('coat', 'jeans')).replace('<div style="display: flex;', '<div style="position: relative; display: flex;') + need_n
             + '<div style="position: relative; display: grid; grid-template-columns: 1.6fr 1fr; gap: 10px; margin-top: auto; padding-top: 14px">' + nbtn(ic('cam', 18, CREAM) + 'Примерить на себе', 'ComposerTryOn.dc.html') + nbtn(SHARE(CREAM) + 'Поделиться', 'StarsCard.dc.html') + '</div>')
save('StarsCard', 'Звёзды: карта знака', [star_card], root=NROOT)
# Z2а · знак есть, вещей нет
star_empty = (star_card.split('<b style="position: relative; display: block; margin-top: 20px')[0]
              + f'<b style="position: relative; display: block; margin-top: 20px; font-size: 16px; line-height: 21px">Из твоего</b>'
              f'<a href="AddSheet.dc.html" style="position: relative; display: flex; align-items: center; gap: 12px; margin-top: 10px; min-height: 72px; padding: 12px; box-sizing: border-box; border: 1.5px dashed {NMUTED}; border-radius: 14px; text-decoration: none; color: {CREAM}">'
              f'<span style="flex: none; width: 40px; height: 40px; border-radius: 20px; background: {CREAM}; display: flex; align-items: center; justify-content: center">{ic("cam", 20, NIGHT)}</span>'
              f'<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 15px; line-height: 20px">Снять свою вещь</b><span style="font-size: 13px; line-height: 17px; color: {NMUTED}">Покажу, что в ней от Скорпиона</span></span></a>'
              '<div style="position: relative; margin-top: auto; padding-top: 14px">' + nbtn('Подобрать базу в магазинах', 'FeedQuery.dc.html', glass=False) + '</div>')
save('StarsCardEmpty', 'Звёзды: вещей пока нет', [star_empty], root=NROOT)

# ---------- сбои
err = ('<div style="margin-top: 16px">' + collage(342, filled={0, 1, 3, 4}, skel=True).replace('class="ob-pulse" ', '') + '</div>'
       '<div style="margin-top: 16px; padding: 14px 16px; background: #ece0e5; border-radius: 16px; display: flex; flex-direction: column; gap: 4px"><b style="font-size: 15px; line-height: 20px">Не собрался</b><span style="font-size: 14px; line-height: 20px; color: #4a4046">Ответы сохранены, ничего заново отвечать не нужно.</span></div>'
       '<div style="margin-top: 12px">' + BTN('Повторить', 'MoodBuild.dc.html') + '</div>')
save('MoodError', 'Мудборд: не собрался', [topbar('', 'Потом', 'Prisms.dc.html'), h1('Собираю твой мудборд', 0), err], root=MROOT, bg=wash(PAL))
OFF_CHIP = ('<div style="display: flex; justify-content: center; margin-top: 8px"><span style="display: flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; background: #272128; color: #fdf7f9; font-size: 13px; line-height: 17px; font-weight: 600">'
            '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #fdf7f9; stroke-width: 2.2; stroke-linecap: round"><path d="M3 3l18 18M8.5 16.5a5 5 0 0 1 7 0M5 12.6a10 10 0 0 1 4.2-2.4M19 12.6a10 10 0 0 0-2.4-1.7M2 8.8a15 15 0 0 1 4.3-2.6M22 8.8A15 15 0 0 0 11 5"/></svg>Нет связи</span></div>')
save('MoodOffline', 'Мудборд: нет сети', [OFF_CHIP, h1('Какое животное про тебя?', 8), sub('Ответы сохраняются на телефоне. Соберу, когда появится связь.'), animal_grid(1),
     '<div style="margin-top: auto; padding-top: 12px">' + BTN('Собрать, когда будет связь', 'Prisms.dc.html', dark=False) + '</div>'], root=MROOT, bg=wash(PAL))

# ---------- дерево на холсте: под деревом стилиста
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Вкладка «Стиль»: два героя и Нить', [
   ('StyleRef', '10 · Стиль: пусто', S('Заголовок «Стиль · Из чего собираю образы». Карточка «Мудборд» того же строя, что звёзды, но из бумаги и фотографий: веер трёх настоящих досок справа, «10 досок свайпом и пара вопросов. Коллаж из твоих вещей», кнопка «Собрать · 4 минуты». Ночная карточка «Звёзды: характер и вкус твоего знака. Без прогнозов», «Указать знак». Третья карточка «Нить» из розы с ниткой водяным знаком: «ИИ-стилист. Спроси, что надеть…», «Спросить».', 'Три героя из разного материала (бумага досок, ночная бумага, роза Нити), не список строк. Без карточки-профиля, пока нечего показывать.', '«Собрать»: M1. Карточка звёзд: шторка даты Z1. Строка Нити: 12.')),
   ('StyleDone', '10а · Собрано', S('Коллаж 2:3 на месте стопки, под ним три слова и палитра, «Поделиться». Ночная карточка выросла: ЗВЁЗДЫ, «Скорпион», «Венера в Весах», архетип, палитра, её вещи, «Открыть ›». Ниже карточка Нити с последней репликой и «Продолжить».', 'Результат живёт на вкладке и зовёт листать: ночная карточка выглядывает из-под сгиба.', 'Коллаж: результат M11. Карточка: карта знака Z2. Образ на сегодня учитывает профиль с завтрашнего утра.')),
   ('StyleProgress', '10б · Не дошла до конца', S('«6 из 10 досок просмотрено. Ответы сохранены», полоса, кнопка «Продолжить · осталось 4 доски». Звёзды и Нить как в пустом.', 'Ответы пишутся на каждом касании, возврат ровно на тот же шаг. Напоминание не чаще раза в 3 дня.', '«Продолжить»: M1 с 7-й доски.'))]),
 ('Мудборд: доски и вопросы (10 досок, ~20 касаний, текста нет)', [
   ('MoodDeck', 'M1 · Доски', S('«3 из 10», «Потом»; «Что из этого твоё?»; растущая полоска палитры «Пока вижу молочный и пудровый»; нынешняя колода с доской 2:3; под ней ✕ · «Пока не знаю» · ♥ (решение владельца: кнопки).', 'Крючок первым: смотреть картинки легко, прогресс виден как награда. Фон флоу — бумага досок, сквозь которую проступают цвета её палитры и растут с каждым ответом (владелец 16.10: фон прохождения уникальный). Тап по доске увеличивает (M1″).', 'Свайп или кнопка: следующая доска. После 10-й: M2. «Потом» сохраняет прогресс (10б).')),
   ('MoodDeckStamp', 'M1′ · Тянет вправо', S('Доска уходит вправо с наклоном, штамп «МОЁ» заливкой, палитра пополнилась: «Чёрный, бордо и кремовый».', 'Та же грамматика штампов, что в колоде вещей.', 'Отпустила: доска улетает, следующая.')),
   ('MoodZoom', 'M1″ · Доска крупно', S('Доска на тёмном во весь экран, щипок приближает, крестик 48.', 'Текст на доске мелкий при 390, нужно читать.', 'Крестик: обратно к колоде.')),
   ('MoodStatus', 'M2 · Что из этого ты', S('Понравившиеся доски строками: миниатюра, название, переключатель «Это я · Хочу так · Красиво» («Красиво» стоит само).', 'Разница «это я / хочу / красиво» и есть смысл анкеты; один тап только там, где «это я».', '«Дальше»: M3.')),
   ('MoodWords', 'M3 · Какая ты', S('Два вопроса на одном экране чипами: «Выбери до трёх» (10 слов, «2 из 3») и «Чего точно не хочешь» (мини, стразы, неон…, «Ничего из этого»).', 'Слова паспорта и границы «Не предлагаю» за один экран.', '«Дальше»: цвета.')),
   ('MoodColors', 'M6 · Цвета', S('Веер образцов, как у колориста: 16 полос вокруг нижней точки, выбранные вытянуты вверх и обведены, под веером чипы с именами цветов и «×»; графит и бордо вытянуты заранее по сохранённому; «Пропустить».', 'Вместо скучной сетки (владелец 19.10) предмет из профессии: веер тянут пальцем, цвет узнаётся по имени в чипе. Спрашиваем про то, что уже видели.', 'Тап по полосе вытягивает или убирает; «Дальше»: животное.')),
   ('MoodAnimal', 'M7 · Животное', S('«Последний вопрос», сетка 3×4 карточек животных с подписями, одно выбрано; «Собрать мудборд».', 'Центральный символ коллажа и крючок для шеринга.', '«Собрать»: M10. «Пропустить»: тоже M10.'))]),
 ('Сборка и результат', [
   ('MoodBuild', 'M10 · Собираю', S('«Собираю твой мудборд · Минута. Можно уйти, пришлю»; кадр анимации: три плитки легли, пантера прилетает (крупнее, с наклоном и тенью) на пунктирное место, остальные дышат; статус «Пантера из твоего ответа · 4 из 8».', 'Анимация (владелец 19.10): плитки прилетают по одной из её ответов (с доски, из Шкафа, из магазинов) с лёгким поворотом, ложатся и выравниваются за 320 мс; «вода» палитры дышит; слова проявляются последними; при reduce motion кроссфейд. Сборка идёт на сервере: уход с экрана ничего не сбрасывает (10в).', 'Готово: M11. Через 45 с: M10′. Ошибка: M12.')),
   ('MoodBuildLong', 'M10′ · Дольше обычного', S('«Дольше обычного. Коллаж дождётся тебя, пришлю пуш», 5 из 8, кнопка «Закрыть, пришли пуш».', 'Не держать её на экране; на вкладке «Собираю · 5 из 8».', 'Пуш «Мудборд готов»: M11.')),
   ('MoodResult', 'M11 · Результат', S('Коллаж 2:3: её вещи (пальто, платье, сумка, кроссовки), город, пантера, камелия, кусок доски; «Тихий шёлк · Собранная · Тёплый графит» с «изменить»; палитра; «Не очень / ♥ Нравится» 1 : 1,6; «Своё фото», «Поделиться».', 'Личное видно в картинке: свои вещи и точные виды, а слова можно переписать (Indyx).', '♥: 10а, профиль ушёл в «Сегодня» и Нить. «Не очень»: M11а. «изменить»: M11б. Листать вниз: «Уточнить».')),
   ('MoodResultBottom', 'M11‴ · Уточнить', S('Ниже кнопок: «Уточнить · По желанию»: «Ещё 4 доски», «Растение», «Место», «Своя фраза · предмет, место, запах»; «Пересобрать»; «Плитки создаёт нейросеть по твоим ответам и вещам».', 'Остальные вопросы после результата, когда она уже получила своё (золотая середина).', 'Каждая строка: свой короткий шаг и пересборка.')),
   ('MoodMeh', 'M11а · Не очень', S('Шторка «Что не так?»: «Не мои цвета», «Не моё настроение», «Как у всех», «Не мои вещи», «Другое»; «Пересобрать с учётом».', 'Отказ без объяснений, но с поводом уточнить; причина уходит в профиль.', '«Пересобрать»: M10 с учётом.')),
   ('MoodWordsSheet', 'M11б · Заменить слово', S('Шторка «Вместо „Собранная“»: слова из её досок и «Своё слово…».', 'Слова выбирает сама, а не получает ярлык.', '«Готово»: слово заменено на результате и на вкладке.')),
   ('MoodPhoto', 'M11в · Своё фото', S('Шторка: «Фото остаётся у тебя на телефоне, мы его не загружаем. Оно встанет в свободную плитку», «Снять» / «Из галереи».', 'Фото после результата, не до (отказ от фото как ответа выше); вклейка локально.', 'Фото встало в плитку, коллаж пересобран без генерации.')),
   ('MoodShare', 'M11г · Поделиться', S('Превью файла 2:3: коллаж, слова, вордмарк SWAP и «создано нейросетью»; «Картинка без твоих данных».', 'Шеринг как вирусный крючок, без ПД в файле.', 'Системная шторка «Поделиться».'))]),
 ('Звёзды: день рождения и карта знака', [
   ('StarsDate', 'Z1 · Когда у тебя день рождения?', S('Отдельный экран на ночной бумаге (владелец 16.10: не шторкой): «‹» и «Не сейчас» сверху, «Когда у тебя день рождения?», «Необязательно. Чтобы собрать образы в духе твоего знака»; рулетки день и месяц (как лента роста), третья «Год, только для Венеры» с «не указывать» первым; живая строка «♏ Скорпион · с 23 октября по 21 ноября»; строка про хранение и удаление; «Знаю знак, выберу сама ›»; «Готово» внизу.', 'Не анкета: рулетка ищет знак, а не заполняет форму. Свой флоу экранами, как у мудборда, весь на ночной бумаге. Год нужен только Венере (решение владельца).', '«Готово»: Z2. Год указан: строка «Венера в Весах» (Z1′). Граница: Z1″.')),
   ('StarsDateYear', 'Z1′ · С годом', S('Год выбран, живая строка стала «♏ Скорпион · Венера в Весах».', 'Награда за год видна сразу, до «Готово».', '«Готово»: Z2 с Венерой.')),
   ('StarsSigns', 'Z1а · Знаю знак', S('Экран «Твой знак»: сетка 12 глифов с именами, «Без даты посчитаю только Солнце», «Готово».', 'Для тех, кто не хочет дату: три касания.', '«Готово»: Z2 без Венеры.')),
   ('StarsBoundary', 'Z1″ · Венера на границе', S('Экран «Венера на границе»: «В твой день Венера переходила из Весов в Скорпиона…», две карточки на выбор, «Пропустить» сверху.', 'Расчёт на полдень честно показывает границу (роадмап этап 3).', 'Выбор: Z2.')),
   ('StarsCard', 'Z2 · Карта знака', S('Ночная бумага во весь экран, бледный глиф, точки и созвездие; «ЗВЁЗДЫ · О ВКУСЕ, НЕ ПРОГНОЗ»; «Скорпион», даты, «Венера в Весах»; архетип; палитра; «Из твоего, как любит Скорпион»: её пальто и джинсы с меткой «Твоя» и кроссовки на плоскостях; «Не хватает кожаной юбки · Есть в магазинах-партнёрах»; «Примерить на себе», «Поделиться»; «Изменить дату».', 'Вау звёзд: её вещи, прочитанные через знак, в ночном тоне рубрики канала. Колеса нет.', '«Примерить на себе»: нынешняя примерка (одна кнопка, под невидимый потолок). «Не хватает»: товар или лента; erid в шторке перехода. Диплинк из поста канала ведёт сюда.')),
   ('StarsCardEmpty', 'Z2а · Вещей нет', S('Та же карта, но вместо раскладки пунктир «Снять свою вещь · Покажу, что в ней от Скорпиона» и кнопка «Подобрать базу в магазинах».', 'Знак работает и без Шкафа, но зовёт снять вещь.', 'Пунктир: шторка «+ Вещь».'))]),
 ('Уточнить и остальное (владелец 19.10: доделать)', [
   ('MoodPlant', 'M8 · Растение', S('«Какое растение про тебя?»: сетка 10 карточек анкеты, одно выбрано; «Пересобрать».', 'Второй символ коллажа, после результата, по желанию.', '«Пересобрать»: M10 с растением.')),
   ('MoodPlace', 'M5 · Место', S('«Где тебе хорошо?»: шесть мест 2×3 (город, дом, лес, горы, вода, простор), одно или два.', 'Свет и фон коллажа.', '«Пересобрать».')),
   ('MoodPhrase', 'M9 · Своя фраза', S('Поле «Предмет, место, запах, звук…», «Без личного: Нить и коллаж видят только слова про стиль», «Пропустить».', 'Единственный текст, и тот после результата (приоритет №1 редактора).', '«Пересобрать».')),
   ('StyleDoneBottom', '10г · Что учитываю в образах', S('Низ вкладки: палитра (мудборд и знак вместе), «Мудборд: Тихий шёлк…», «Знак: Скорпион, Венера в Весах», «Не предлагаю: мини, стразы, неон», «Магазины: графит и бордо по сохранённому»; у строк «изменить».', 'Один стиль-профиль видно целиком: что именно берут «Сегодня» и Нить.', '«изменить»: шторка слов, дата, чипы; меняется с завтрашнего утра.')),
   ('StarsShare', 'Z4 · Поделиться картой', S('Превью файла 2:3 на ночи: знак, Венера, архетип, палитра, её вещи, вордмарк SWAP и «образ по знаку». «Картинка без твоих данных».', 'Шеринг знака: «смотри, это твой знак» (главная надежда роадмапа на пересылки).', 'Системная шторка «Поделиться».')),
   ('StyleBuilding', '10в · Собираю', S('Вкладка во время сборки: карточка «Собираю мудборд: 5 из 8 плиток. Пришлю, когда будет готов», полоса дышит, «Смотреть сборку»; звёзды и Нить как обычно.', 'Уход с экрана ничего не сбрасывает (владелец 19.10): ответы пишутся на каждом касании, сборка идёт на сервере, вернуться можно на тот же кадр.', '«Смотреть сборку»: M10. Готово: пуш и 10а.'))]),
 ('Сбои', [
   ('MoodError', 'M12 · Не собрался', S('Полусобранный коллаж, плашка «Не собрался · Ответы сохранены, ничего заново отвечать не нужно», «Повторить».', 'Ответы не теряются.', '«Повторить»: M10.')),
   ('MoodOffline', 'M12′ · Нет сети', S('Сверху «Нет связи», вопросы работают с телефона, кнопка «Собрать, когда будет связь».', 'Доски и карточки лежат в кэше после первого входа.', 'Связь вернулась: сборка уходит сама.'))]),
]
H_EDGES = [(0, 0, 'прошла мудборд'), (1, 0, 'тянет доску'), (1, 3, 'дальше'), (2, 0, 'готово'), (3, 0, 'год указан'), (3, 3, 'готово')]
c = json.load(open(P + 'canvas.json')); b = c['boards']
fs = b['FlowStylist.dc.html']
FX, FY = -120, fs['y'] + fs['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
open(P + 'StyleRef.dc.html', 'w').write(open(P + 'FeedRef.dc.html').read().replace('name="Feed"', 'name="Prisms"').replace('Лента вещей (это 13)', 'Стиль (это 10)'))
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Вкладка «Стиль»: мудборд и звёзды как две призмы разного материала, строка Нити. Золотая середина: 10 досок и четыре коротких вопроса без текста (~20 касаний, ~4 минуты), остальное после результата как «Уточнить»; звёзды — одна шторка с рулетками, год только ради Венеры. Главное — вау результата: её вещи внутри коллажа и в ночной карте знака. Как собирается коллаж и считается Венера — отдельно, здесь только экраны.</div>')
for r, (rt, row_) in enumerate(ROWS):
    parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: {tops[r] - FY - 116}px; {UNB}; font-size: 26px; line-height: 32px; color: #fdf7f9">{rt}</div>')
    for col, (scr, title, cp) in enumerate(row_):
        key = scr + '.dc.html'
        e = b.get(key, {}); e.update(x=col * PC, y=tops[r], w=W, h=H, title=title, is_interactive=True); b[key] = e
        if key not in c['order']: c['order'].append(key)
        parts.append(card(lx(col) + W + 24, tops[r] - FY + 16, title.split(' · ', 1)[-1], cp))
for r, col, text in H_EDGES:
    y = tops[r] - FY + 560; x = lx(col) + W; n = PC - W - 1
    A.seg(True, x, y, n, '#b9a6ae')
    w = len(text) * 9 + 12
    parts.append(label(text, x + n // 2 - w // 2, y - 34, w, '#e6d6dc'))
open(P + 'FlowStyle.dc.html', 'w').write(doc('Стиль: состояния', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowStyle.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': 'Стиль: состояния'}
o = [x for x in c['order'] if x != 'FlowStyle.dc.html']
o.insert(o.index('StyleRef.dc.html'), 'FlowStyle.dc.html'); c['order'] = o
b['Prisms.dc.html']['title'] = '10 · Стиль'
c['notes']['style_tree'] = {'x': 0, 'y': FY - 260, 'text': 'Стиль: состояния', 'kind': 'title1', 'maxW': FW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('tree at', FX, FY, FW, FH, len(_NEW), _NEW)
