# Доска «Подписка: что есть, что стоит нам, сколько в каком тарифе» (владелец 19.10) по 05-subscription.md v4.1.
import sys, os, json
here = os.path.dirname(os.path.abspath(__file__))
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc = f4['doc']
P = sys.argv[1] + '/project/'
UNB = "font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; letter-spacing: -0.02em"
INK, MUTED, LINE, ROSE, NIGHT, CREAM = '#272128', '#6b5e64', '#e6d6dc', '#9b3a57', '#1C1B36', '#F4EAEB'
FREE_BG, BASIC_BG, PRO_BG = '#f3eee7', '#fdf7f9', NIGHT
W = 2040
COLS = '430px 300px 300px 330px 330px'

# ---- карточки тарифов
def plan_card(x, title, price, sub, lines, bg, fg, muted, w=600):
    ls = ''.join(f'<span style="display: flex; gap: 10px; font-size: 15px; line-height: 21px"><span style="flex: none; color: {muted}">·</span><span>{l}</span></span>' for l in lines)
    return (f'<div style="position: absolute; left: {x}px; top: 150px; width: {w}px; height: 300px; box-sizing: border-box; padding: 22px 24px; border-radius: 24px; background: {bg}; color: {fg}; display: flex; flex-direction: column; gap: 6px; box-shadow: inset 0 0 0 1px {LINE if bg != NIGHT else "transparent"}">'
            f'<span style="display: flex; align-items: baseline; justify-content: space-between"><b style="{UNB}; font-size: 24px; line-height: 28px">{title}</b><b style="{UNB}; font-size: 24px; line-height: 28px">{price}</b></span>'
            f'<span style="font-size: 14px; line-height: 19px; color: {muted}">{sub}</span><span style="height: 8px"></span>{ls}</div>')
cards = (plan_card(48, 'Бесплатно', '0 ₽', 'Всё, что стоит нам ≈ 0 ₽, плюс разовое «вау» на входе. Постоянно ≈ 10 ₽ в месяц на активную',
                   ['Образ на сегодня вещами, «почему так»', 'На ней: первые 3 дня, потом нет (подарок раз в месяц — по замеру партнёрки)', '3 примерки из магазинов на всю жизнь', 'Нить 5 ответов в месяц, мудборд 1 сборка', 'Шкаф, пэкшоты, звёзды, лента, сохранённое'], FREE_BG, INK, MUTED)
         + plan_card(696, 'Basic', '399 ₽ / мес', 'Полное приложение. Нетто с цены 362 ₽, себестоимость обычной ≈ 234 ₽, маржа ≈ +130 ₽',
                     ['На ней каждое утро (новых сочетаний в бюджете 30 кредитов ≈ 15 пар, остальное из кэша)', '3 примерки из магазинов в месяц', 'Нить 30 ответов, мудборд пересборка раз в месяц', 'Образ недели фото, без видео', 'Обычная очередь рендера'], BASIC_BG, INK, MUTED)
         + plan_card(1344, 'Pro', '699 ₽ / мес', 'Примеряй всё, что видишь. Нетто 634 ₽, себестоимость обычной ≈ 434 ₽, маржа ≈ +200 ₽',
                     ['На ней каждое утро, новых сочетаний вдвое больше (60 кредитов)', 'Примерки из магазинов и карты знака без счёта', 'Видео 2 раза в месяц, Нить без потолка и с разбором Шкафа', 'Мудборд пересборка раз в неделю', 'Очередь первой; живой стилист первой (следующий MVP)'], PRO_BG, CREAM, '#B9AFB7'))

# ---- матрица
ROWS = [
 ('Образ на сегодня («Сегодня»)', [
   ('Образ вещами с «почему так»', 'стилист на пул + Pillow ≈ 0 ₽', 'каждый день', 'каждый день', 'каждый день'),
   ('Ты в образе на своём фото', 'цепочка fashn balanced: 12,9 ₽ за вещь, новая пара 25,8 ₽; повтор из кэша 0 ₽', 'первые 3 дня после входа', '**каждое утро**: новые сочетания в бюджете, дальше из кэша', '**каждое утро**, новых сочетаний вдвое больше'),
   ('Бюджет новых рендеров (невидимый)', 'кредит fashn 6,45 ₽', '≈ 12 кредитов разово', '**30 кредитов ≈ 194 ₽**', '**60 кредитов ≈ 387 ₽**'),
   ('Образ недели (суббота)', 'фото 0 ₽ из кэша · видео ≈ 18 ₽', 'фото', 'фото', '**с видео 2 раза в месяц**'),
 ]),
 ('Примерки на себе по желанию', [
   ('Вещь из ленты магазинов, карты знака, Шкафа', '12,9 ₽ за примерку', '3 на всю жизнь', '3 в месяц', '**без счёта** (в бюджете)'),
   ('Первая примерка на входе', 'quality 19,35 ₽ + видео ≈ 18 ₽', '2 примерки + видео', '—', '—'),
   ('Очередь рендера', '—', 'обычная', 'обычная', '**первой**'),
 ]),
 ('Нить (ИИ-стилист)', [
   ('Ответы', 'Haiku ≈ 1 ₽ · Sonnet 2–3 ₽', '5 в месяц', '30 в месяц', '**без потолка** (60 в сутки техн.)'),
   ('Разбор Шкафа, память, длинные ответы', 'Sonnet 2–3 ₽', '—', 'короткие', '**да**'),
 ]),
 ('Мудборд и звёзды', [
   ('Мудборд: сборка', 'Claude + плитки (Pexels + 2 генерации) ≈ 15 ₽', '1 сборка', '1 сборка', '1 сборка'),
   ('Мудборд: пересборка, «Уточнить»', '≈ 15 ₽', 'раз в 3 месяца', 'раз в месяц', '**раз в неделю**'),
   ('Звёзды: знак, Венера, карта', 'эфемериды 0 ₽', 'да', 'да', 'да'),
   ('Образ под знак на ней («Примерить на себе»)', 'как примерка 12,9–38,7 ₽', 'из 3 разовых', 'из 3 в месяц', 'без счёта (в бюджете)'),
 ]),
 ('Шкаф и свои вещи', [
   ('Своя вещь: фото, автоопределение', 'Claude vision ≈ 1 ₽', 'без ограничений', 'без ограничений', 'без ограничений'),
   ('Пэкшот своей вещи (вырезка фона)', 'u2netp 0 ₽ · fashn запас 6,45 ₽', 'без ограничений', 'без ограничений', 'без ограничений'),
   ('Образы, конструктор, «Из магазинов»', '0 ₽', 'да', 'да', 'да'),
 ]),
 ('Магазины и остальное', [
   ('Лента, поиск, сохранённое, переход в магазин', '0 ₽ (партнёрка приносит нам)', 'да', 'да', 'да'),
   ('Пуши по вкусу и по сохранённому', '0 ₽', 'да', 'да', 'да'),
   ('События, профиль, данные', '0 ₽', 'да', 'да', 'да'),
   ('Живой стилист (следующий MVP)', 'оплата стилисту отдельно', '—', 'позже', '**вход первой**'),
 ]),
]
def md(t):
    out, bold = '', False
    for part in t.split('**'):
        out += (f'<b style="color: {INK}">{part}</b>' if bold else part); bold = not bold
    return out
parts = [f'<div style="position: absolute; left: 48px; top: 40px; {UNB}; font-size: 30px; line-height: 36px; color: {INK}">Подписка: что есть в приложении, что стоит нам, сколько в каком тарифе</div>',
         f'<div style="position: absolute; left: 48px; top: 84px; width: 1900px; font-size: 15px; line-height: 21px; color: {MUTED}">По 05-subscription.md v4.1 (19.10). Режим fashn balanced, fast не используем. Бюджет кредитов невидим: при исчерпании не блокируем, а показываем уже отрендеренные сочетания. Курс 86 ₽/$, налог УСН 6 % и ЮKassa 3,5 % вычтены из цены. Продажа через сайт и бот, в сторах на этих ценах не сходится.</div>',
         cards]
y = 480
parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {COLS}; gap: 0 16px; font-size: 12px; line-height: 16px; font-weight: 700; color: {MUTED}; border-bottom: 1px solid {LINE}; padding-bottom: 8px"><span>Функция</span><span>Что стоит нам за единицу</span><span style="padding: 2px 8px; border-radius: 8px; background: {FREE_BG}">Бесплатно</span><span style="padding: 2px 8px; border-radius: 8px; background: {BASIC_BG}; box-shadow: inset 0 0 0 1px {LINE}">Basic · 399 ₽</span><span style="padding: 2px 8px; border-radius: 8px; background: {NIGHT}; color: {CREAM}">Pro · 699 ₽</span></div>'); y += 40
for title, rows in ROWS:
    parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; font-size: 19px; line-height: 24px; font-weight: 700; color: {INK}">{title}</div>'); y += 36
    for name, cost, free, basic, pro in rows:
        parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {COLS}; gap: 0 16px; align-items: start; font-size: 14px; line-height: 18px; color: {INK}; border-bottom: 1px solid #f0e6ea; padding: 8px 0">'
                     f'<span style="font-weight: 600">{name}</span><span style="color: {MUTED}">{cost}</span><span style="color: {MUTED}">{md(free)}</span><span>{md(basic)}</span><span>{md(pro)}</span></div>'); y += 48
    y += 18
parts.append(f'<div style="position: absolute; left: 48px; top: {y + 6}px; width: 1944px; font-size: 14px; line-height: 20px; color: {MUTED}">Главное условие обеих цен — кэш по шагам цепочки рендера (не построен): после 2–3 недель большинство пар из её Шкафа уже отрендерены, и утро на ней почти бесплатно. Серверы ≈ 4 300 ₽ в месяц покрываются с 30 подписчиц. Бесплатная база должна стоить ≈ 10 ₽ в месяц на активную, иначе она не окупается ни при каком числе подписчиц.</div>')
H = y + 90
open(P + 'SubTable.dc.html', 'w').write(doc('Подписка: тарифы и функции', W, H, '#fdf7f9', '\n'.join(parts)))
c = json.load(open(P + 'canvas.json')); b = c['boards']
fp = b['FlowPush.dc.html']
b['SubTable.dc.html'] = {'x': fp['x'], 'y': fp['y'] + fp['h'] + 200, 'w': W, 'h': H, 'title': 'Подписка: тарифы и функции'}
if 'SubTable.dc.html' not in c['order']:
    c['order'].insert(c['order'].index('PushTable.dc.html') + 1, 'SubTable.dc.html')
c['notes']['sub_table'] = {'x': fp['x'] + 120, 'y': fp['y'] + fp['h'] + 200 - 70, 'text': 'Подписка', 'kind': 'title1', 'maxW': 800}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('subtable', W, H, b['SubTable.dc.html'])
