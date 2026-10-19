# Заглушка (19.10): оригинал build_wvar.py удалён чисткой /private/tmp. Даёт имена, которые читает префикс
# build_shkaf.py (page, ic, UNB, SHADOW, ROOT, nav, header, TRY, SW, JE, CO, SNAP, P). Экраны Шкафа этим файлом
# заново не собрать: они целы в swapnew/project и на холсте.
import sys, os
here = os.path.dirname(os.path.abspath(__file__))
t = open(os.path.join(here, 'build_today.py')).read()
_g = {'__name__': 'today', 'sys': sys}
exec(compile(t[:t.index("screens = {}")], 'today', 'exec'), _g)
P, page, ic, UNB, SHADOW, ROOT, nav, header, TRY, B = (_g[k] for k in ('P', 'page', 'ic', 'UNB', 'SHADOW', 'ROOT', 'nav', 'header', 'TRY', 'B'))
SW, JE, CO = B('aec13ef396dd34d8dacf9bbb2f28c982'), B('70617f69710708fa7db9cfaf55894d94'), B('2a043e6b49fab4b10f417e41ad4ea673')
SNAP = '<span style="display: block; height: 136px; border-radius: 12px; background: #ece0e5"></span>'
SUB = '4 образа · 12 вещей'
