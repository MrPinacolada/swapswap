# Шторка пушей (владелец 19.10: вариант «А + цикл Б»): одна шторка с тремя текстами по поводу, напоминание строкой
# на «Сегодня» раз в 3 дня, не больше трёх раз, «Больше не предлагать». Дерево «Пуши» под деревом «Стиль».
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_shkaf.py')).read()
g = {'__name__': 'sk', 'sys': sys, '__file__': os.path.join(here, 'build_shkaf.py')}
exec(compile(src[:src.index('# 11 · наполненный шкаф')], 'sk', 'exec'), g)
P, page, ic, UNB = g['P'], g['page'], g['ic'], g['UNB']
ROOT = "position: relative; width: 390px; height: 844px; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
BELL = '<svg width="28" height="28" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: #9b3a57; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z"/><path d="M10 20a2 2 0 0 0 4 0"/></svg>'
XI = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" style="fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round"><path d="M6 6l12 12M18 6L6 18"/></svg>'

def sheet(title, text, back):
    return ('<div aria-hidden="true" style="position: absolute; inset: 0; z-index: 20; background: rgba(20,17,19,.5)"></div>'
            f'<section role="dialog" aria-label="{title}" style="position: absolute; left: 0; right: 0; bottom: 0; z-index: 21; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
            '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 16px; border-radius: 2px; background: #d8c9cf"></span>'
            f'<span style="width: 52px; height: 52px; border-radius: 26px; background: #f3dde4; display: flex; align-items: center; justify-content: center">{BELL}</span>'
            f'<b style="margin-top: 14px; font-size: 22px; line-height: 28px; text-wrap: balance">{title}</b>'
            f'<p style="margin: 8px 0 0; font-size: 15px; line-height: 21px; color: #4a4046; text-wrap: pretty">{text}</p>'
            f'<a href="{back}" style="margin-top: 18px; height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 13px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Включить пуши</a>'
            f'<a href="{back}" style="margin-top: 4px; display: flex; align-items: center; justify-content: center; min-height: 44px; font-size: 14px; font-weight: 600; color: #6b5e64; text-decoration: none">Не сейчас</a></section>')
def over(name, title, under, sheet_html):
    body = (f'<div aria-hidden="true" style="position: absolute; inset: 0"><dc-import name="{under}" hint-size="390px,844px"></dc-import></div>' + sheet_html)
    open(P + name + '.dc.html', 'w').write(page(title, body, root=ROOT))
over('PushAsk', 'Пуши: пока образ примеряется', 'WaitHold', sheet('Пришлю, когда образ будет готов', 'Один пуш, когда примерка закончится. Ночью не пишу, тихие часы с 22 до 9.', 'WaitHold.dc.html'))
over('PushAskMood', 'Пуши: пока собирается мудборд', 'MoodBuild', sheet('Пришлю, когда коллаж соберётся', 'Один пуш, когда мудборд будет готов. Приложение можно закрыть.', 'MoodBuild.dc.html'))
over('PushAskNit', 'Пуши: пока Нить думает', 'StylistLong', sheet('Пришлю, когда Нить ответит', 'Один пуш с ответом. Ночью не пишу.', 'StylistLong.dc.html'))

# цикл Б: тихая строка на «Сегодня» (раз в 3 дня, не больше трёх раз, «Больше не предлагать» убирает навсегда)
t = open(P + 'Today.dc.html').read()
row = ('<div style="position: absolute; left: 24px; right: 24px; top: 112px; z-index: 3; display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 0 6px 0 14px; border-radius: 14px; background: rgba(20,17,19,.45); box-shadow: inset 0 0 0 1px rgba(255,255,255,.18); color: #ffffff">'
       '<span style="flex: 1; font-size: 14px; line-height: 18px">Утренний образ пушем?</span>'
       '<a href="PushAsk.dc.html" style="display: flex; align-items: center; height: 36px; padding: 0 12px; border-radius: 10px; background: rgba(255,255,255,.92); color: #272128; text-decoration: none; font-size: 14px; font-weight: 600">Включить</a>'
       f'<a href="Today.dc.html" aria-label="Больше не предлагать" style="width: 36px; height: 36px; display: flex; align-items: center; justify-content: center; color: rgba(255,255,255,.8)">{XI}</a></div>')
anchor = '<a href="Profile.dc.html" aria-label="Профиль"'
assert t.count(anchor) == 1
t = t.replace(anchor, row + anchor, 1).replace('<title>Сегодня</title>', '<title>Сегодня: напоминание про пуши</title>')
open(P + 'TodayPushRow.dc.html', 'w').write(t)

# ---------- дерево «Пуши» под деревом «Стиль»
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Шторка по поводу: там, где она сама ждёт результата', [
   ('PushAsk', 'П1 · Пока образ примеряется', S('Над 6а: колокольчик, «Пришлю, когда образ будет готов», «Один пуш, когда примерка закончится. Ночью не пишу, тихие часы с 22 до 9», «Включить пуши», «Не сейчас».', 'Первая просьба с честным поводом, в момент ожидания (вариант А). Один показ на повод.', '«Включить»: системный запрос; «Не сейчас»: без объяснений, следующий повод не раньше чем через 3 дня.')),
   ('PushAskMood', 'П2 · Пока собирается мудборд', S('Над M10: та же шторка, «Пришлю, когда коллаж соберётся», «Приложение можно закрыть».', 'Тот же компонент, другой текст под повод.', 'Как П1.')),
   ('PushAskNit', 'П3 · Пока Нить думает', S('Над 12а′ «Дольше обычного»: «Пришлю, когда Нить ответит», «Один пуш с ответом. Ночью не пишу».', 'Третий повод, тот же компонент.', 'Как П1.')),
   ('TodayPushRow', 'П4 · Напоминание на «Сегодня»', S('Тихая стеклянная строка под датой: «Утренний образ пушем?», «Включить», крестик «Больше не предлагать».', 'Цикл Б: раз в 3 дня, не больше трёх раз; крестик убирает навсегда, дальше только «Уведомления · Выключены» в профиле.', '«Включить»: шторка П1 с текстом про утренний образ. Крестик: строка исчезает насовсем.'))]),
]
c = json.load(open(P + 'canvas.json')); b = c['boards']
fs = b['FlowStyle.dc.html']
FX, FY = -120, fs['y'] + fs['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Пуши (владелец 19.10, вариант «А + цикл Б»): одна шторка, три текста по поводу: образ на входе, сборка мудборда, долгий ответ Нити. Напоминание строкой на «Сегодня» раз в 3 дня, максимум три раза, «Больше не предлагать». Тексты пушей — константы, тихие часы 22:00–09:00 по Москве.</div>')
for r, (rt, row_) in enumerate(ROWS):
    parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: {tops[r] - FY - 116}px; {UNB}; font-size: 26px; line-height: 32px; color: #fdf7f9">{rt}</div>')
    for col, (scr, title, cp) in enumerate(row_):
        key = scr + '.dc.html'
        e = b.get(key, {}); e.update(x=col * PC, y=tops[r], w=W, h=H, title=title, is_interactive=True); b[key] = e
        if key not in c['order']: c['order'].append(key)
        parts.append(card(lx(col) + W + 24, tops[r] - FY + 16, title.split(' · ', 1)[-1], cp))
open(P + 'FlowPush.dc.html', 'w').write(doc('Пуши: шторка и напоминание', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowPush.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': 'Пуши: шторка и напоминание'}
o = [x for x in c['order'] if x != 'FlowPush.dc.html']
o.insert(o.index('PushAsk.dc.html'), 'FlowPush.dc.html'); c['order'] = o
c['notes']['push_tree'] = {'x': 0, 'y': FY - 260, 'text': 'Пуши: шторка и напоминание', 'kind': 'title1', 'maxW': FW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)
print('push tree at', FX, FY, FW, FH)
