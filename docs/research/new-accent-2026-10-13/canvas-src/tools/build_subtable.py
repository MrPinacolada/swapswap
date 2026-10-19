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
cards = (plan_card(48, 'Бесплатно', '0 ₽', '«Образ дня вещами всегда; на твоём фото первые утра». Разово ≈ 120 ₽ на новичка, постоянно ≈ 10 ₽ в месяц',
                   ['Образ на сегодня вещами, «почему так», Шкаф, звёзды, лента, пуши', 'На ней: первые 2 открытия (+1 за новую свою вещь, до 2); потом готовые образы из кэша', 'Вход: одна примерка на себе с видео, второй попытки нет', '1 примерка из магазина на всю жизнь; образ под знак на себе 1 раз', 'Нить 5 разговоров в месяц, мудборд 1 сборка и «Уточнить»'], FREE_BG, INK, MUTED)
         + plan_card(696, 'Basic', '399 ₽ / мес', '«Каждое утро ты в образе на своём фото». Нетто 362 ₽, себестоимость обычной ≈ 283 ₽, маржа ≈ +80 ₽ (смесь ≈ +100)',
                     ['На ней каждое утро: бюджет 32 кредита темпом (≈ 10 новых пар + резерв на новые вещи + 4 примерки)', '4 примерки из магазинов в месяц, счётчик на кнопке', 'Нить 60 ответов, 61-й коротко без образов', 'Образ недели фото, видео 1 раз в месяц', 'Мудборд пересборка раз в месяц'], BASIC_BG, INK, MUTED)
         + plan_card(1344, 'Pro', '699 ₽ / мес', '«Каждую субботу ты в образе на видео. Примеряй на себе вещи и целые образы из магазинов до покупки». Нетто 634 ₽, себестоимость обычной ≈ 468 ₽, маржа ≈ +165 ₽',
                     ['На ней каждое утро: бюджет 56 кредитов', '10 примерок в месяц, в том числе целый образ из магазина на себе', 'Видео образа недели каждую субботу', 'Нить без потолка, Sonnet для разбора Шкафа; мудборд раз в неделю', 'Очередь первой; живой стилист первой (следующий MVP)'], PRO_BG, CREAM, '#B9AFB7'))

# ---- матрица
ROWS = [
 ('Образ на сегодня («Сегодня»)', [
   ('Образ вещами с «почему так»', 'стилист на пул + Pillow ≈ 0 ₽', 'каждый день', 'каждый день', 'каждый день'),
   ('Ты в образе на своём фото', 'balanced 12,9 ₽ за вещь; новая пара 25,8 ₽, поверх кэша 12,9, повтор 0 ₽', 'первые **2 открытия**, +1 за новую свою вещь (до 2); потом готовые образы из кэша', '**каждое утро**: новые сочетания темпом, повторы из «любимых»', '**каждое утро**, новых сочетаний больше'),
   ('Бюджет кредитов в месяц (невидимый, темпом)', 'кредит 6,45 ₽', '≈ 12 разово', '**32 ≈ 206 ₽**: 20 образ + 4 новые вещи + 8 примерки', '**56 ≈ 361 ₽**: 32 образ + 4 новые вещи + 20 примерки'),
   ('Новая своя вещь на ней', 'один рендер 12,9 ₽', 'продлевает бесплатное окно на день', '**всегда** (резерв 2 рендера)', '**всегда** (резерв)'),
   ('Образ недели (суббота)', 'фото 0 ₽ из кэша · видео ≈ 18 ₽', 'фото', 'фото; **видео 1 раз в месяц**', '**видео каждую субботу**'),
 ]),
 ('Примерки на себе по желанию', [
   ('Вещь из ленты магазинов, карты знака, Шкафа (счётчик на кнопке)', '12,9 ₽ за примерку', '**1** на всю жизнь (+1 за третью свою вещь)', '**4 в месяц**', '**10 в месяц**'),
   ('Целый образ из магазина на себе, вещь из ленты с твоими вещами', '2–3 примерки за образ', '—', '—', '**да**, из тех же 10'),
   ('Первая примерка на входе', 'quality 19,35 ₽ + видео ≈ 18 ₽', '1 примерка + видео, без второй попытки', '—', '—'),
   ('Очередь рендера', '—', 'обычная', 'обычная', '**первой**'),
 ]),
 ('Нить (ИИ-стилист)', [
   ('Ответы (быстрые чипы бесплатны)', 'Haiku ≈ 1 ₽ · Sonnet 2–3 ₽', '5 разговоров в месяц', '**60 в месяц**, 61-й коротко без образов', '**без потолка** (60 в сутки техн.)'),
   ('Разбор Шкафа, память, длинные ответы', 'Sonnet 2–3 ₽', '—', 'короткие', '**да**'),
 ]),
 ('Мудборд и звёзды', [
   ('Мудборд: сборка', 'Claude + плитки (Pexels + 2 генерации) ≈ 15 ₽', '1 сборка', '1 сборка', '1 сборка'),
   ('Мудборд: пересборка (с генерацией)', '≈ 15 ₽', 'раз в 3 месяца', 'раз в месяц', '**раз в неделю**'),
   ('Мудборд: «Уточнить» без генерации', '≈ 0 ₽', 'да', 'да', 'да'),
   ('Звёзды: знак, Венера, карта', 'эфемериды 0 ₽', 'да', 'да', 'да'),
   ('Образ под знак на ней («Примерить на себе»)', 'как примерка 12,9–38,7 ₽', '**первый раз бесплатно**', 'из 4 в месяц', 'из 10 в месяц'),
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
         f'<div style="position: absolute; left: 48px; top: 84px; width: 1900px; font-size: 15px; line-height: 21px; color: {MUTED}">По 05-subscription.md v5 (19.10, после гейтов ux + csm + pm + ba: «в целом хватит» при условиях). Режим fashn balanced, fast не используем. Бюджет утра невидим и отпускается темпом; при исчерпании показываем «Сегодня из твоих любимых» (кэш). Счётчик есть только на кнопке примерки. Курс 86 ₽/$, налог УСН 6 % и ЮKassa 3,5 % вычтены из цены. Продажа через сайт и бот, в сторах на этих ценах не сходится.</div>',
         cards]
y = 480
parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {COLS}; gap: 0 16px; font-size: 12px; line-height: 16px; font-weight: 700; color: {MUTED}; border-bottom: 1px solid {LINE}; padding-bottom: 8px"><span>Функция</span><span>Что стоит нам за единицу</span><span style="padding: 2px 8px; border-radius: 8px; background: {FREE_BG}">Бесплатно</span><span style="padding: 2px 8px; border-radius: 8px; background: {BASIC_BG}; box-shadow: inset 0 0 0 1px {LINE}">Basic · 399 ₽</span><span style="padding: 2px 8px; border-radius: 8px; background: {NIGHT}; color: {CREAM}">Pro · 699 ₽</span></div>'); y += 40
for title, rows in ROWS:
    parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; font-size: 19px; line-height: 24px; font-weight: 700; color: {INK}">{title}</div>'); y += 36
    for name, cost, free, basic, pro in rows:
        parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {COLS}; gap: 0 16px; align-items: start; font-size: 14px; line-height: 18px; color: {INK}; border-bottom: 1px solid #f0e6ea; padding: 8px 0">'
                     f'<span style="font-weight: 600">{name}</span><span style="color: {MUTED}">{cost}</span><span style="color: {MUTED}">{md(free)}</span><span>{md(basic)}</span><span>{md(pro)}</span></div>'); y += 48
    y += 18
parts.append(f'<div style="position: absolute; left: 48px; top: {y + 6}px; width: 1944px; font-size: 14px; line-height: 20px; color: {MUTED}">Условия обеих цен: кэш по шагам цепочки рендера построен до продажи (сейчас промежуточные кадры в S3 не пишутся); бюджет отпускается темпом по неделям; новая своя вещь всегда получает рендер; balanced = 2 кредита (владелец 19.10: fast 1, каждый уровень +1), отчёт «Деньги» пока считает 1 и занижает расход вдвое — починить. Серверы ≈ 4 300 ₽ в месяц покрываются с 35–45 подписчиц. Бесплатная база ≈ 10 ₽ в месяц на активную сходится только с партнёркой.</div>')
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
