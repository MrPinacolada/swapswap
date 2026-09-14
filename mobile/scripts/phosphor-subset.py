"""Сабсет иконочного шрифта Phosphor (regular) под глифы, которыми пользуется приложение.

ЛИЦЕНЗИЯ: Phosphor Icons, @phosphor-icons/web 2.1.2, MIT, Copyright (c) 2020-2021 Phosphor Icons.
Текст лицензии и происхождение: src/assets/Phosphor.LICENSE.txt, реестр: THIRD_PARTY_NOTICES.md.
Сабсет это модификация, MIT её разрешает при сохранении уведомления: скрипт дописывает
name-таблицу (ID 0 копирайт, ID 13 текст MIT, ID 14 URL), чтобы уведомление ехало внутри самого
TTF, а не только комментарием (Hermes-байткод комментариев не несёт).

Запуск (нужен fontTools: `pip install fonttools`), из mobile/:
    npm pack @phosphor-icons/web@2.1.2 && tar xzf phosphor-icons-web-2.1.2.tgz
    python3 scripts/phosphor-subset.py package

Пишет src/assets/Phosphor.ttf и печатает карту глифов для src/lib/phosphor.ts. Имена в WANT это
имена из style.css Phosphor (класс `ph-<имя>`). Добавил иконку сюда — добавь и в PHOSPHOR_GLYPHS.
Меняешь версию пакета: обнови PIN, sha256 в Phosphor.LICENSE.txt и год копирайта, если сменился.
"""
import hashlib
import json
import re
import sys

from fontTools.subset import main as subset_main
from fontTools.ttLib import TTFont

PIN = '2.1.2'
UPSTREAM_SHA256 = '06b91e022b7ee899a63efced879392a74f0bacbda54e4467e9f663220d173a10'
COPYRIGHT = 'Copyright (c) 2020-2021 Phosphor Icons'
LICENSE_URL = 'https://github.com/phosphor-icons/web/blob/master/LICENSE'

WANT = """cards heart coat-hanger user plus t-shirt
x check caret-left caret-right caret-down caret-up arrow-left arrow-right dots-three dots-three-vertical
sliders-horizontal funnel magnifying-glass camera image images share-network info chat-circle bell map-pin
gift sparkle tag trash pencil-simple arrow-counter-clockwise bookmark-simple house storefront handbag dress
hoodie pants sneaker scissors ruler shopping-bag user-circle squares-four stack eye eye-slash lock
warning-circle question star copy link phone envelope-simple paper-plane-tilt arrow-up-right lightning
sun moon clock calendar minus arrows-left-right arrows-clockwise swap hand-heart smiley baby""".split()

pkg = sys.argv[1]
src_ttf = f'{pkg}/src/regular/Phosphor.ttf'
digest = hashlib.sha256(open(src_ttf, 'rb').read()).hexdigest()
if digest != UPSTREAM_SHA256:
    sys.exit(f'исходный Phosphor.ttf не совпадает с пином {PIN}: sha256 {digest}')
license_text = open(f'{pkg}/LICENSE', encoding='utf8').read()

css = open(f'{pkg}/src/regular/style.css', encoding='utf8').read()
rules = dict(re.findall(r'\.ph\.ph-([a-z0-9-]+):before\s*\{\s*content:\s*"\\([0-9a-f]+)";', css))
missing = [w for w in WANT if w not in rules]
if missing:
    sys.exit(f'нет в шрифте: {missing}')
glyphs = {w: int(rules[w], 16) for w in WANT}
unicodes = ','.join('U+%04X' % c for c in glyphs.values())
out = 'src/assets/Phosphor.ttf'
subset_main([src_ttf, f'--unicodes={unicodes}', f'--output-file={out}', '--no-layout-closure', '--name-IDs=*'])

# Уведомление внутри файла: копирайт, полный текст MIT, URL лицензии (условие MIT для копий).
font = TTFont(out)
name = font['name']
for nid, value in ((0, COPYRIGHT), (13, license_text), (14, LICENSE_URL)):
    name.setName(value, nid, 3, 1, 0x409)
    name.setName(value, nid, 1, 0, 0)
font.save(out)
print(json.dumps(glyphs, indent=1))
