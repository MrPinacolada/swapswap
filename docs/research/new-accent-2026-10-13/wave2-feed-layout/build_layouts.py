"""Макеты компоновки карточки ленты 2.0 (20.10): три варианта на одном кадре с холста."""
import os
import subprocess
import sys

ROOT = '/Users/bob/work/swapswap/docs/research/new-accent-2026-10-13/canvas-src'
OUT = os.path.dirname(os.path.abspath(__file__))
PHOTO = 'file://' + ROOT + '/feedreal/' + (sys.argv[1] if len(sys.argv) > 1 else 'ff-dress.jpg')
TAG = sys.argv[2] if len(sys.argv) > 2 else 'a'

HEART = 'M12 21s-7.5-4.7-7.5-10.6A4.4 4.4 0 0 1 12 7.6a4.4 4.4 0 0 1 7.5 2.8C19.5 16.3 12 21 12 21Z'
ICON = {
    'x': '<path d="M6 6l12 12M18 6L6 18"/>',
    'heart': f'<path d="{HEART}"/>',
    'out': '<path d="M7 17 17 7M9 7h8v8"/>',
    'similar': '<rect x="8" y="3" width="12" height="15" rx="2"/><path d="M5 7v12a2 2 0 0 0 2 2h9"/>',
    'tryon': '<circle cx="10" cy="5" r="2.2"/><path d="M6.5 21l1.2-8.5h4.6L13.5 21M7.7 12.5 5.5 9.5M12.3 12.5l2.2-3"/><path d="M18.5 3v4M16.5 5h4"/>',
    'hanger': '<path d="M9.8 7a2.2 2.2 0 1 1 2.2 2.2v1.3L3.4 17.2a1 1 0 0 0 .6 1.8h16a1 1 0 0 0 .6-1.8L12 10.5"/><path d="M19 2.5v4M17 4.5h4"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    'shirt': '<path d="M8 4l-5 3 2 4 2-1v10h10V10l2 1 2-4-5-3c-.5 1.5-2 2.5-4 2.5S8.5 5.5 8 4Z"/>',
}


def ic(name, size=24, color='#ffffff', w=1.9, fill='none'):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" style="flex:none;fill:{fill};stroke:{color};'
            f'stroke-width:{w};stroke-linecap:round;stroke-linejoin:round">{ICON[name]}</svg>')


SH = 'filter: drop-shadow(0 1px 3px rgba(0,0,0,.35))'
TSH = 'text-shadow: 0 1px 4px rgba(0,0,0,.35)'
GLASS = 'backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px)'


def bar():
    # Тёмный бар с выемкой (как в приложении): R 29, плечи 10, светлый диск 50.
    return f'''<svg width="390" height="84" viewBox="0 0 390 84" style="position:absolute;left:0;bottom:0">
<path d="M0 0 H157.3 A10 10 0 0 1 166.7 7.4 A29 29 0 0 0 223.3 7.4 A10 10 0 0 1 232.7 0 H390 V84 H0 Z" fill="#141113"/></svg>
<div style="position:absolute;left:170px;bottom:59px;width:50px;height:50px;border-radius:25px;background:#fdf7f9;display:flex;align-items:center;justify-content:center;box-shadow:0 3px 10px rgba(20,17,19,.22)">{ic('shirt', 24, '#232323', 1.7, '#232323')}</div>
<div style="position:absolute;left:0;right:0;bottom:0;height:84px;display:grid;grid-template-columns:repeat(5,1fr);padding:7px 8px 24px;box-sizing:border-box;font:500 12px/14px Golos Text,system-ui;color:rgba(255,255,255,.62)">
<div style="display:flex;flex-direction:column;align-items:center;gap:3px">{ic('search',24,'rgba(255,255,255,.62)')}Сегодня</div>
<div style="display:flex;flex-direction:column;align-items:center;gap:3px">{ic('hanger',24,'rgba(255,255,255,.62)')}Шкаф</div><div></div>
<div style="display:flex;flex-direction:column;align-items:center;gap:3px">{ic('similar',24,'rgba(255,255,255,.62)')}Стиль</div>
<div style="display:flex;flex-direction:column;align-items:center;gap:3px;color:#fff;font-weight:700">{ic('out',24,'#fff')}Магазины</div></div>'''


def frame(inner, title):
    return f'''<div style="position:relative;width:390px;height:844px;background:#141113;color:#fff;font-family:'Golos Text',system-ui,sans-serif;overflow:hidden">
<img src="{PHOTO}" style="position:absolute;left:0;top:0;width:390px;height:790px;object-fit:cover;object-position:50% 0">
<div style="position:absolute;left:16px;right:10px;top:54px;display:flex;justify-content:space-between;align-items:center">
<b style="font-size:18px;line-height:24px;{TSH}">Для тебя</b><span style="{SH}">{ic('search',24)}</span></div>
{inner}{bar()}
<div style="position:absolute;left:0;right:0;top:0;padding:4px 8px;font:700 13px/16px system-ui;color:#fff;background:rgba(20,17,19,.0)"></div>
</div><div style="font:700 15px/20px system-ui;color:#272128;padding:10px 4px 0">{title}</div>'''


def col_item(icon, label=None, active=False):
    lab = f'<span style="font:600 11px/13px Golos Text,system-ui;{TSH}">{label}</span>' if label else ''
    return f'<div style="display:flex;flex-direction:column;align-items:center;gap:3px;min-width:56px;{SH}">{icon}{lab}</div>'


def column(bottom=128):
    # Пять одинаковых значков: реакции крупнее (30), инструменты 26 с подписями; без кругов и капсулы.
    return (f'<div style="position:absolute;right:8px;bottom:{bottom}px;display:flex;flex-direction:column;align-items:center;gap:16px">'
            + col_item(ic('heart', 32, '#fff', 2))
            + col_item(ic('x', 30, '#fff', 2.1))
            + '<div style="height:2px"></div>'
            + col_item(ic('similar', 26), 'Похожие')
            + col_item(ic('tryon', 26), 'Примерить')
            + col_item(ic('hanger', 26), 'В шкаф')
            + '</div>')


GO = ('<span style="height:40px;padding:0 16px;border-radius:20px;background:#fdf7f9;color:#272128;display:inline-flex;'
      'align-items:center;gap:6px;font:600 15px/1 Golos Text,system-ui">В магазин' + ic('out', 16, '#272128', 2) + '</span>')


def v1():
    # Колонка без капсулы; текст без стекла по строкам: мягкий скрим только под текстом снизу.
    return frame(f'''<div style="position:absolute;left:0;right:0;bottom:84px;height:260px;background:linear-gradient(rgba(20,17,19,0),rgba(20,17,19,.55))"></div>
{column()}
<div style="position:absolute;left:16px;right:96px;bottom:128px">
<div style="font:700 12px/16px Golos Text,system-ui;letter-spacing:.06em;opacity:.85;{TSH}">FINN FLARE</div>
<div style="margin-top:2px;font:700 20px/25px Golos Text,system-ui;{TSH}">Платье миди А-силуэта</div>
<div style="margin-top:12px;display:flex;align-items:center;gap:14px"><b style="font:800 20px/1 Unbounded,Golos Text,system-ui;{TSH}">2 999 ₽</b>{GO}</div>
</div>''', '1 · Колонка без капсулы')


def v2():
    # Одна стеклянная карточка снизу: текст, цена, «В магазин» и ряд из пяти действий.
    act = lambda i, l, w=1.9: (f'<div style="display:flex;flex-direction:column;align-items:center;gap:3px;flex:1">{i}'
                              f'<span style="font:600 11px/13px Golos Text,system-ui;color:rgba(255,255,255,.88)">{l}</span></div>')
    return frame(f'''<div style="position:absolute;left:12px;right:12px;bottom:128px;border-radius:24px;{GLASS};background:rgba(20,17,19,.42);box-shadow:inset 0 0 0 1px rgba(255,255,255,.12);padding:14px 16px 10px">
<div style="font:700 12px/16px Golos Text,system-ui;letter-spacing:.06em;opacity:.8">FINN FLARE</div>
<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:12px;margin-top:2px">
<div style="font:700 19px/24px Golos Text,system-ui">Платье миди А-силуэта</div></div>
<div style="margin-top:10px;display:flex;align-items:center;justify-content:space-between"><b style="font:800 20px/1 Unbounded,Golos Text,system-ui">2 999 ₽</b>{GO}</div>
<div style="margin:12px -4px 0;padding-top:10px;border-top:1px solid rgba(255,255,255,.12);display:flex">
{act(ic('heart', 24), 'Нравится')}{act(ic('x', 24), 'Не моё')}{act(ic('similar', 24), 'Похожие')}{act(ic('tryon', 24), 'Примерить')}{act(ic('hanger', 24), 'В шкаф')}</div>
</div>''', '2 · Одна карточка снизу')


def v3():
    # Колонка значков без капсулы справа + одна стеклянная карточка слева, низы на одной линии.
    return frame(f'''{column()}
<div style="position:absolute;left:12px;right:84px;bottom:128px;border-radius:20px;{GLASS};background:rgba(20,17,19,.38);box-shadow:inset 0 0 0 1px rgba(255,255,255,.12);padding:12px 14px 14px">
<div style="font:700 12px/16px Golos Text,system-ui;letter-spacing:.06em;opacity:.8">FINN FLARE</div>
<div style="margin-top:2px;font:700 19px/24px Golos Text,system-ui">Платье миди А-силуэта</div>
<div style="margin-top:12px;display:flex;align-items:center;justify-content:space-between"><b style="font:800 19px/1 Unbounded,Golos Text,system-ui">2 999 ₽</b>{GO}</div>
</div>''', '3 · Колонка + карточка')


page = f'''<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600;700&family=Unbounded:wght@800&display=swap" rel="stylesheet">
</head><body style="margin:0;background:#f4ebef;display:flex;gap:20px;padding:16px">
<div>{v1()}</div><div>{v2()}</div><div>{v3()}</div></body></html>'''
html = os.path.join(OUT, f'mock-{TAG}.html')
open(html, 'w').write(page)
png = os.path.join(OUT, f'mock-{TAG}.png')
subprocess.run(['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '--headless=new', '--disable-gpu',
                '--hide-scrollbars', '--window-size=1250,920', '--virtual-time-budget=4000',
                f'--screenshot={png}', 'file://' + html], capture_output=True, timeout=60)
print(png, os.path.exists(png))
