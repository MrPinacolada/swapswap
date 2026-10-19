# Доска «Прибыль в месяц от числа пользователей» (владелец 19.10): серверы 2 200 + 650, новичок ≈ 190 ₽, подписка v5.
import sys, os, json
here = os.path.dirname(os.path.abspath(__file__))
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc = f4['doc']
P = sys.argv[1] + '/project/'
UNB = "font-family: Unbounded, 'Golos Text', system-ui, sans-serif; font-weight: 800; letter-spacing: -0.02em"
INK, MUTED, LINE, ROSE, GREEN, NIGHT = '#272128', '#6b5e64', '#e6d6dc', '#a8425f', '#2f7a4f', '#1C1B36'

# ---- параметры (05-subscription.md v5)
NET_BASIC, NET_PRO = 362, 634           # нетто с цены после ЮKassa 3,5 % и УСН 6 %
COST_BASIC, COST_PRO = 261, 526         # себестоимость подписчицы в месяц, смесь лёгкая/обычная/тяжёлая
FREE_COST = 10                          # постоянная себестоимость бесплатной активной в месяц
NEWBIE = 120                            # разовое «вау» на входе после правок владельца 19.10: без второй попытки, 2 утра на ней, 1 примерка
SERVERS = 2200 + 650                    # Timeweb + VDS KZ (владелец 19.10)
def servers(n): return SERVERS + (1500 if n >= 3000 else 0) + (4000 if n >= 10000 else 0)   # допущение роста
def pnl(n, conv=0.05, new_share=0.20, partner=0.0, pro_share=0.2):
    paying = n * conv
    basic, pro = paying * (1 - pro_share), paying * pro_share
    margin = basic * (NET_BASIC - COST_BASIC) + pro * (NET_PRO - COST_PRO)
    free = (n - paying) * FREE_COST
    newb = n * new_share * NEWBIE
    srv = servers(n)
    part = n * partner
    return dict(paying=paying, margin=margin, free=free, newb=newb, srv=srv, part=part, total=margin - free - newb - srv + part)
def breakeven_conv(n, new_share=0.20, partner=0.0):
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if pnl(n, mid, new_share, partner)['total'] >= 0: hi = mid
        else: lo = mid
    return hi
def rub(v):
    s = f'{abs(round(v)):,}'.replace(',', ' ')
    return ('−' if v < 0 else '+' if v > 0 else '') + s
def cell(v, strong=False):
    col = GREEN if v > 0 else (ROSE if v < 0 else INK)
    return f'<span style="color: {col}; font-weight: {700 if strong else 500}">{rub(v)}</span>'

NS = [100, 300, 1000, 3000, 10000]
W = 2040
parts = [f'<div style="position: absolute; left: 48px; top: 40px; {UNB}; font-size: 30px; line-height: 36px; color: {INK}">Прибыль в месяц от числа пользователей</div>',
         f'<div style="position: absolute; left: 48px; top: 84px; width: 1944px; font-size: 15px; line-height: 21px; color: {MUTED}">Подписка v5 (Basic 399 / Pro 699, 4 : 1), серверы 2 200 + 650 = 2 850 ₽ в месяц (с ростом: +1 500 от 3 000 активных, +4 000 от 10 000, допущение). Нетто с цены после ЮKassa 3,5 % и УСН 6 %: Basic 362, Pro 634; себестоимость подписчицы по смеси: Basic 261, Pro 526 (маржа ≈ +101 / +108). Бесплатная активная ≈ 10 ₽ в месяц. Новенькая ≈ 120 ₽ разово (вау с видео 37, 2 утра на ней 52, мудборд 15, 1 примерка 13, вход 2; владелец 19.10: без второй попытки, 2 утра, 1 примерка). Активные = открывают приложение 8+ дней в месяц. Маркетинг не считается.</div>']
y = 170
def table(title, note, header, rows, y):
    parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; font-size: 20px; line-height: 26px; font-weight: 700; color: {INK}">{title}</div>'); y += 30
    if note:
        parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; font-size: 14px; line-height: 19px; color: {MUTED}">{note}</div>'); y += 30
    cols = f'repeat({len(header)}, minmax(0, 1fr))'
    parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {cols}; gap: 0 12px; font-size: 12px; line-height: 16px; font-weight: 700; color: {MUTED}; border-bottom: 1px solid {LINE}; padding-bottom: 6px">' + ''.join(f'<span>{h}</span>' for h in header) + '</div>'); y += 32
    for r in rows:
        parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; display: grid; grid-template-columns: {cols}; gap: 0 12px; font-size: 15px; line-height: 20px; color: {INK}; border-bottom: 1px solid #f0e6ea; padding: 8px 0">' + ''.join(f'<span>{c}</span>' for c in r) + '</div>'); y += 40
    return y + 26

# Таблица 1: база, по строкам
rows = []
for n in NS:
    r = pnl(n)
    rows.append([f'<b>{n:,}</b>'.replace(',', ' '), f'{round(r["paying"])} (5 %)', cell(r['margin']), cell(-r['free']), cell(-r['newb']), cell(-r['srv']), cell(r['total'], True)])
y = table('1. База: конверсия 5 %, новеньких 20 % от активных в месяц, партнёрки нет',
          'Каждая строка: подписчицы приносят маржу, бесплатные и новенькие стоят, серверы фиксированы. Итог в месяц.',
          ['Активных', 'Платящих', 'Маржа подписки', 'Бесплатные (10 ₽)', 'Новенькие (120 ₽)', 'Серверы', 'Итог в месяц'], rows, y)

# Таблица 2: сценарии
hdr = ['Активных', 'База', 'Конверсия 10 %', 'Новеньких 10 %', 'Партнёрка 20 ₽ на активную', 'Партнёрка 50 ₽', 'Конверсия 10 % + новеньких 10 % + партнёрка 20 ₽']
rows = []
for n in NS:
    rows.append([f'<b>{n:,}</b>'.replace(',', ' '), cell(pnl(n)['total']), cell(pnl(n, conv=0.10)['total']), cell(pnl(n, new_share=0.10)['total']),
                 cell(pnl(n, partner=20)['total']), cell(pnl(n, partner=50)['total']), cell(pnl(n, conv=0.10, new_share=0.10, partner=20)['total'], True)])
y = table('2. Что меняет картину: по одному рычагу и все вместе',
          'Партнёрка = комиссия Admitad в среднем на активную в месяц (сейчас в «Деньги» не импортируется, цифра для ориентира: 10 % покупающих × 200 ₽ ≈ 20 ₽). Новеньких 10 % = рост вдвое медленнее или половина новичков без своего фото (без вау на ней).', hdr, rows, y)

# Таблица 3: порог безубыточности
rows = []
for n in NS:
    rows.append([f'<b>{n:,}</b>'.replace(',', ' '), f'{breakeven_conv(n) * 100:.0f} %', f'{breakeven_conv(n, new_share=0.10) * 100:.0f} %', f'{breakeven_conv(n, partner=20) * 100:.0f} %', f'{breakeven_conv(n, new_share=0.10, partner=20) * 100:.0f} %', f'{breakeven_conv(n, new_share=0.0) * 100:.0f} %'])
y = table('3. Какая конверсия в подписку нужна, чтобы выйти в ноль',
          'Доля платящих среди активных, при которой итог месяца = 0. Последняя колонка: без притока новеньких (установившаяся база).',
          ['Активных', 'База', 'Новеньких 10 %', 'Партнёрка 20 ₽', 'Новеньких 10 % + партнёрка 20 ₽', 'Без новеньких'], rows, y)

parts.append(f'<div style="position: absolute; left: 48px; top: {y}px; width: 1944px; padding: 16px 18px; box-sizing: border-box; border-radius: 16px; background: #f3eee7; font-size: 15px; line-height: 22px; color: {INK}">'
             f'<b>Что видно.</b> Подписка сама по себе в плюсе (маржа ≈ +100 ₽ с платящей) и серверы закрывает с ≈ 30 платящих. Но при конверсии 5 % на одну платящую приходится 19 бесплатных (≈ 190 ₽ в месяц) и 4 новенькие (≈ 480 ₽ разово), поэтому итог отрицательный на любом масштабе и растёт с базой. '
             f'Бизнес сходится только тремя путями, лучше вместе: конверсия в подписку выше обычных 5 % (порог см. таблицу 3), партнёрка ≈ 20–50 ₽ на активную, приток новеньких без вау на ней для части (10 % вместо 20 %). Первый замер (§7 документа) должен дать три числа: конверсию стены, партнёрку на активную и долю новеньких, дошедших до фото. Единица вызова fashn подтверждена: balanced = 2 кредита.</div>')
H = y + 150
open(P + 'ProfitTable.dc.html', 'w').write(doc('Прибыль в месяц от числа пользователей', W, H, '#fdf7f9', '\n'.join(parts)))
c = json.load(open(P + 'canvas.json')); b = c['boards']
st = b['SubTable.dc.html']
b['ProfitTable.dc.html'] = {'x': st['x'], 'y': st['y'] + st['h'] + 160, 'w': W, 'h': H, 'title': 'Прибыль в месяц от числа пользователей'}
if 'ProfitTable.dc.html' not in c['order']:
    c['order'].insert(c['order'].index('SubTable.dc.html') + 1, 'ProfitTable.dc.html')
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
# те же числа текстом для документа
print('profit', W, H)
for n in NS:
    r = pnl(n); print(n, round(r['paying']), rub(r['margin']), rub(-r['free']), rub(-r['newb']), rub(-r['srv']), 'итог', rub(r['total']), '| conv10', rub(pnl(n, conv=0.10)['total']), '| new10', rub(pnl(n, new_share=0.10)['total']), '| part20', rub(pnl(n, partner=20)['total']), '| all', rub(pnl(n, 0.10, 0.10, 20)['total']), '| be', f"{breakeven_conv(n)*100:.0f}% / {breakeven_conv(n, 0.10, 20)*100:.0f}% / {breakeven_conv(n, 0.0)*100:.0f}%")
