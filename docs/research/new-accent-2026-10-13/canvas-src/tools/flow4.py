# Заглушка (19.10): оригинал flow4.py удалён чисткой /private/tmp; восстановлен по FlowStyle.dc.html.
ROSE, INK = '#9b3a57', '#272128'
W, H = 390, 844
P = 750                     # шаг колонки: телефон 390 + карточка 300 + поля
HEAD = '<!doctype html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n<title>Стиль: состояния</title>\n<script src="./support.js"></script>\n</head>\n<body>\n<x-dc>\n<helmet>\n<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600;700&amp;family=Unbounded:wght@700;800&amp;display=swap">\n<style>\nbody{margin:0}\na{color:#9b3a57}a:hover{color:#7d2c45}\n</style>\n</helmet>\n'
TAIL = '</div>\n</x-dc>\n<script type="text/x-dc" data-dc-script data-props=\'{"$preview":{"width":6204,"height":6100}}\'>\nclass Component extends DCLogic {\n  renderVals() {\n    return {};\n  }\n}\n</script>\n</body>\n</html>\n'
def doc(title, w, h, bg, inner):
    return (HEAD.replace('<title>Стиль: состояния</title>', '<title>' + title + '</title>')
            + f'<div style="position: relative; width: {w}px; height: {h}px; background: {bg}; color: #272128; font-family: \'Golos Text\', system-ui, sans-serif; overflow: hidden">\n' + inner + '\n'
            + TAIL.replace('"width":6204,"height":6100', f'"width":{w},"height":{h}'))
def label(text, left, top, w, color, size=15, align='center'):
    return f'<div style="position: absolute; left: {left}px; top: {top}px; width: {w}px; text-align: {align}; font-size: {size}px; line-height: 20px; font-weight: 600; color: {color}">{text}</div>'
def card(left, top, title, parts):
    ps = ''.join(f'<p style="margin: 10px 0 0; font-size: 15px; line-height: 21px"><span style="display: block; font-size: 12px; line-height: 16px; font-weight: 700; color: {ROSE}">{l}</span>{t}</p>' for l, t in parts)
    return (f'<div style="position: absolute; left: {left}px; top: {top}px; width: 300px; box-sizing: border-box; padding: 16px 18px 18px; background: #fdf7f9; border-radius: 16px; color: {INK}">'
            f'<b style="display: block; font-size: 18px; line-height: 24px">{title}</b>{ps}</div>')
class Arrows:
    def __init__(self): self.out, self.n = [], 0
    def seg(self, horizontal, x, y, n, color):
        self.n += 1; i = self.n
        head = (f'<defs><marker id="dc-arrow-head-filled-{i}" orient="auto" markerWidth="5" markerHeight="5" refX="2" refY="2" overflow="visible">'
                f'<path d="M0 0 L4 2 L0 4 Z" fill="{color}" stroke="none" style="stroke: none; fill: {color}; fill: context-stroke"/></marker></defs>')
        st = f'position: absolute; overflow: visible; fill: none; stroke: {color}; stroke-width: 4; stroke-linecap: round; stroke-linejoin: round'
        if horizontal:
            self.out.append(f'<svg width="{n}" height="8" viewBox="0 0 {n} 8" preserveAspectRatio="none" style="{st}; left: {x}px; top: {y - 4}px; width: {n}px; height: 8px">{head}<path d="M 0 4 L {n - 8} 4" marker-end="url(#dc-arrow-head-filled-{i})"></path></svg>')
        else:
            self.out.append(f'<svg width="8" height="{n}" viewBox="0 0 8 {n}" preserveAspectRatio="none" style="{st}; left: {x - 4}px; top: {y}px; width: 8px; height: {n}px">{head}<path d="M 4 0 L 4 {n - 8}" marker-end="url(#dc-arrow-head-filled-{i})"></path></svg>')
boards, order, positions = {}, [], {}
