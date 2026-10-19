# Профиль 2.0 (README §22): пульт «на ком и по каким меркам примеряю», дерево состояний.
import sys, os, json, re
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, 'build_today.py')).read()
g = {'__name__': 'h', 'sys': sys}
exec(compile(src[:src.index("screens = {}")], 'h', 'exec'), g)
P = sys.argv[1] + '/project/'
page, ic0, UNB = g['page'], g['ic'], g['UNB']
EXTRA = {'back': '<path d="M15 6l-6 6 6 6"/>', 'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>'}
def ic(name, size=24, color='currentColor', w=1.8):
    if name in EXTRA:
        return f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" style="flex: none; fill: none; stroke: {color}; stroke-width: {w}; stroke-linecap: round; stroke-linejoin: round">{EXTRA[name]}</svg>'
    return ic0(name, size, color, w)
w1 = open(os.path.join(here, 'build_wait1.py')).read()
gw = {'__name__': 'w1', 'sys': sys}
exec(compile(w1[:w1.index("section = lambda")], 'w1', 'exec'), gw)
silhouette, FIGS, chip_row, tape = gw['silhouette'], gw['FIGS'], gw['chip_row'], gw['tape']
HER = '/_blob/abc6db1bb16956ee6dedeeb31dccce26'
ROOT = "position: relative; width: 390px; height: 844px; box-sizing: border-box; padding: 54px 24px 34px; display: flex; flex-direction: column; background: #f4ebef; color: #272128; font-family: 'Golos Text', system-ui, sans-serif; overflow: hidden"
CHEV = lambda: ic('chev', 18, '#6b5e64', 2)

def navbar(title, back='Today.dc.html'):
    return (f'<div style="position: relative; display: flex; align-items: center; justify-content: center; height: 44px; margin: 4px -12px 0">'
            f'<a href="{back}" aria-label="Назад" style="position: absolute; left: 0; top: 0; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #272128">{ic("back", 24, "#272128", 2)}</a>'
            f'<b style="font-size: 17px; line-height: 22px; font-weight: 600">{title}</b></div>')
who = ('<div style="display: flex; align-items: center; gap: 12px; margin-top: 12px">'
       # гейты 15.10: фото для примерки (в рост) не аватар, буква имени
       '<span aria-hidden="true" style="flex: none; width: 52px; height: 52px; border-radius: 26px; background: #ece0e5; display: flex; align-items: center; justify-content: center; font-size: 22px; font-weight: 600; color: #6b5e64">А</span>'
       '<span style="flex: 1; display: flex; flex-direction: column"><b style="font-size: 20px; line-height: 25px">Аня</b></span>'
       '<a href="Profile.dc.html" style="display: flex; align-items: center; min-height: 44px; font-size: 14px; font-weight: 600; text-decoration: none; color: #9b3a57">Изменить</a></div>')

# ---- карточка примерки: фото и мерки рядом (композитка)
FIG_SHORT = 'Талия заметна'
def mrow(label, value, first=False, fig=False, empty=False, active=False):
    v = (f'<span style="color: #9b3a57">Указать</span>' if empty else value)
    sil = ''   # гейты 15.10: мини-силуэт в строке убран, хватает слов
    bg = 'background: #ece0e5; margin: 0 -8px; padding: 0 8px; border-radius: 10px;' if active else ''
    return (f'<a href="ProfileEdit.dc.html" style="display: flex; align-items: center; justify-content: space-between; gap: 8px; height: 44px; {bg} {"" if first else "border-top: 1px solid #e6d6dc;"} text-decoration: none; color: #272128">'
            f'<span style="display: flex; flex-direction: column"><span style="font-size: 12px; line-height: 15px; font-weight: 600; color: #6b5e64">{label}</span>'
            f'<span style="display: flex; align-items: center; gap: 4px; font-size: 16px; line-height: 21px; font-weight: 600">{sil}{v}</span></span>{CHEV()}</a>')
def tcard(photo=True, empty=(), active=None):
    if photo:
        ph = (f'<a href="ProfilePhoto.dc.html" aria-label="Фото для примерки: заменить" style="position: relative; flex: none; display: block; width: 132px; height: 220px; border-radius: 14px; overflow: hidden; background: #ece0e5">'
              f'<img src="{HER}" alt="Твоё фото для примерки" style="width: 100%; height: 100%; object-fit: cover; object-position: 50% 0">'
              '<span style="position: absolute; left: 8px; bottom: 8px; padding: 3px 9px; border-radius: 999px; background: rgba(20,17,19,.6); color: #ffffff; font-size: 12px; line-height: 16px; font-weight: 600">Заменить</span></a>')
    else:
        ph = (f'<a href="Photo.dc.html" style="flex: none; width: 132px; height: 220px; box-sizing: border-box; border: 1.5px dashed #6b5e64; border-radius: 14px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 10px; text-align: center; text-decoration: none; color: #272128">'
              f'{ic("cam", 24, "#272128")}<span style="font-size: 13px; line-height: 17px; font-weight: 600">Фото в полный рост</span></a>')
    rows = (mrow('Фигура', FIG_SHORT, first=True, fig=True, empty='fig' in empty, active=active == 'fig') + mrow('Рост', '165 см', empty='h' in empty, active=active == 'h')
            + mrow('Верх', 'M', empty='top' in empty, active=active == 'top') + mrow('Низ', '44', empty='bottom' in empty, active=active == 'bottom')
            + mrow('Обувь', '38', empty='shoe' in empty, active=active == 'shoe'))   # владелец 15.10: пятая мерка
    return (f'<section aria-label="Для примерки" style="margin-top: 16px; padding: 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 20px; display: flex; gap: 14px">'
            f'{ph}<div style="flex: 1; min-width: 0; display: flex; flex-direction: column">{rows}</div></section>')
trust = ''   # владелец 15.10: строку под карточкой убрать
def switch(on=True):
    return (f'<span role="switch" aria-checked="{"true" if on else "false"}" style="flex: none; position: relative; width: 50px; height: 30px; border-radius: 15px; background: {"#a8425f" if on else "#b3a1a9"}">'
            f'<span style="position: absolute; top: 3px; {"right" if on else "left"}: 3px; width: 24px; height: 24px; border-radius: 12px; background: #ffffff; box-shadow: 0 1px 3px rgba(0,0,0,.2)"></span></span>')
daily = ('<div style="display: flex; align-items: center; gap: 12px; margin-top: 12px; padding: 12px 14px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px">'
         '<span style="flex: 1; display: flex; flex-direction: column; gap: 2px"><b style="font-size: 15px; line-height: 20px">Образ на мне каждое утро</b>'
         '<span style="font-size: 13px; line-height: 18px; color: #6b5e64">Выключишь, и «Сегодня» покажет образ вещами</span></span>' + switch(True) + '</div>')
def row(label, value='', href='Profile.dc.html', dot=False, first=False):
    d = '<span aria-label="Есть ответ" style="width: 8px; height: 8px; border-radius: 4px; background: #d2718e"></span>' if dot else ''
    return (f'<a href="{href}" style="display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 14px; {"" if first else "border-top: 1px solid #e6d6dc;"} text-decoration: none; color: #272128">'
            f'<span style="flex: 1; font-size: 16px; line-height: 21px">{label}</span>{d}<span style="font-size: 15px; color: #6b5e64">{value}</span>{CHEV()}</a>')
def group(rows, mt=16):
    return f'<div style="margin-top: {mt}px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden">' + ''.join(rows) + '</div>'
settings = group([row('Город', 'Казань', first=True), row('Уведомления', 'Включены'), row('Telegram', 'Подключён'),
                  row('Позвать подругу', '', 'Profile.dc.html'), row('Написать нам', '', 'Profile.dc.html', dot=True)])
privacy = group([row('Данные и приватность', '', 'ProfilePrivacy.dc.html', first=True), row('Документы', '', 'ProfileDocs.dc.html')], 12)
# подвал (владелец 15.10: «с футером что-то не то»): «Выйти» строкой с номером, ниже по центру тихо удаление и версия
footer = (group(['<a href="Login.dc.html" style="display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 0 14px; text-decoration: none; color: #272128">'
                 '<span style="flex: 1; font-size: 16px; line-height: 21px; font-weight: 500">Выйти</span>'
                 '<span style="font-size: 14px; color: #6b5e64">+7 ··· ··· ·· 42</span></a>'], 12)
          + '<div style="display: flex; flex-direction: column; align-items: center; margin-top: 18px">'
          '<a href="ProfileDelete.dc.html" style="display: flex; align-items: center; min-height: 44px; padding: 0 12px; text-decoration: none; color: #6b5e64; font-size: 14px">Удалить аккаунт</a>'
          '<span style="font-size: 12px; line-height: 16px; color: #6b5e64">Версия 2.0.0</span></div>')

_NEW = []
def save(name, title, parts, extra=''):
    body = '<div style="flex: none; display: flex; flex-direction: column">\n' + '\n'.join(parts) + '\n</div>' + extra
    open(P + name + '.dc.html', 'w').write(page(title, body, root=ROOT)); _NEW.append(name)

TOP = [navbar('Профиль'), who]
save('Profile', 'Профиль', TOP + [tcard(), trust, daily, settings, privacy, footer])
# низ того же экрана (прокручен): строки, приватность, подвал
save('ProfileBottom', 'Профиль: внизу', ['<div style="flex: none; display: flex; flex-direction: column; margin-top: -250px">' + '\n'.join(TOP + [tcard(), trust, daily, settings, privacy, footer]) + '</div>'])
# 15а–15а‴ · правка мерок: шторка открывается только по тапу на строку справа от фото (владелец 15.10)
tiles = []
for i, (name, sx, wx, hx) in enumerate(FIGS):
    sel = i == 2
    ring = 'inset 0 0 0 2px #272128' if sel else 'inset 0 0 0 1px #e6d6dc'
    tiles.append(f'<button type="button" role="radio" aria-checked="{"true" if sel else "false"}" aria-label="{name}" style="height: 100px; padding: 0; border: 0; border-radius: 14px; background: #fdf7f9; box-shadow: {ring}; display: flex; align-items: center; justify-content: center">{silhouette(sx, wx, hx)}</button>')
# гейты 15.10: выбор = сохранение и закрытие; без «Готово», подсказок и сносок. «Готово» только у роста (лента)
def msheet(title, body, caption='', done=False, unknown=True):
    cap = f'<span style="font-size: 13px; line-height: 18px; color: #6b5e64">{caption}</span>' if caption else '<span></span>'
    nz = ('<a href="Profile.dc.html" style="display: flex; align-items: center; min-height: 44px; font-size: 14px; font-weight: 600; text-decoration: none; color: #6b5e64">Не знаю</a>' if unknown else '')
    foot = f'<div style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 10px">{cap}{nz}</div>' if (caption or nz) else ''
    btn = ('<a href="Profile.dc.html" style="margin-top: 8px; height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 14px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">Готово</a>' if done else '')
    return ('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.45)"></div>'
            f'<section role="dialog" aria-label="{title}" style="position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
            '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
            f'<b style="font-size: 20px; line-height: 26px">{title}</b>'
            + body + foot + btn + '</section>')
fig_body = '<div role="radiogroup" aria-label="Фигура" style="display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-top: 14px">' + ''.join(tiles) + '</div>'
h_body = (f'<div style="display: flex; align-items: baseline; justify-content: center; gap: 6px; margin-top: 14px"><span style="{UNB}; font-size: 34px; line-height: 40px">165</span><span style="font-size: 16px; color: #6b5e64">см</span></div>'
          + tape)
def size_body(vals, sel):
    bs = []
    for v in vals:
        on = v == sel
        st = 'background: #272128; color: #ffffff' if on else 'background: #fdf7f9; color: #272128; box-shadow: inset 0 0 0 1px #e6d6dc'
        bs.append(f'<button type="button" role="radio" aria-checked="{"true" if on else "false"}" style="height: 48px; padding: 0; border: 0; border-radius: 999px; {st}; font: inherit; font-size: 16px; font-weight: 600">{v}</button>')
    # «Не знаю» вариантом на всю строку: тап сохраняет «не знаю» и закрывает, как любой размер
    bs.append('<button type="button" role="radio" aria-checked="false" style="grid-column: 1 / -1; height: 48px; padding: 0; border: 0; border-radius: 999px; background: #fdf7f9; box-shadow: inset 0 0 0 1px #e6d6dc; color: #6b5e64; font: inherit; font-size: 15px; font-weight: 600">Не знаю</button>')
    return '<div role="radiogroup" style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-top: 14px">' + ''.join(bs) + '</div>'
EDIT_BASE = lambda k: TOP + [tcard(active=k), daily, settings]
save('ProfileEdit', 'Профиль: фигура', EDIT_BASE('fig'), extra=msheet('Фигура', fig_body, 'Плечи и бёдра равны, талия заметна'))
save('ProfileEditHeight', 'Профиль: рост', EDIT_BASE('h'), extra=msheet('Рост', h_body, done=True))
save('ProfileEditTop', 'Профиль: размер верха', EDIT_BASE('top'), extra=msheet('Размер верха', size_body(['XS', 'S', 'M', 'L', 'XL', '2XL', '3XL', '4XL'], 'M'), unknown=False))
save('ProfileEditBottom', 'Профиль: размер низа', EDIT_BASE('bottom'), extra=msheet('Размер низа', size_body(['40', '42', '44', '46', '48', '50', '52', '54'], '44'), unknown=False))
save('ProfileEditShoes', 'Профиль: размер обуви', EDIT_BASE('shoe'), extra=msheet('Размер обуви', size_body(['35', '36', '37', '38', '39', '40', '41', '42'], '38'), unknown=False))
# 15б · фото нет: пунктир «не хватает», мерки «Указать»
save('ProfileNoPhoto', 'Профиль: без фото', TOP + [tcard(photo=False, empty=('h', 'bottom')),
     '<p style="margin: 8px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Образы на тебе появятся, когда будет фото. Пока «Сегодня» показывает образ вещами.</p>', settings, privacy])
# 15в · шторка фото для примерки
sheet = ('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.5)"></div>'
         '<section role="dialog" aria-label="Фото для примерки" style="position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column; align-items: center">'
         '<span aria-hidden="true" style="width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
         '<b style="align-self: flex-start; font-size: 20px; line-height: 26px">Фото для примерки</b>'
         f'<img src="{HER}" alt="Твоё фото для примерки" style="margin-top: 14px; width: 180px; height: 240px; border-radius: 16px; object-fit: cover; object-position: 50% 0">'
         f'<span style="display: flex; align-items: center; gap: 6px; margin-top: 10px; font-size: 14px; line-height: 20px; font-weight: 600">{ic("check", 18, "#9b3a57", 2.4)}Подходит: видно с головы до обуви</span>'
         f'<a href="Photo.dc.html" style="align-self: stretch; margin-top: 16px; height: 56px; display: flex; align-items: center; justify-content: center; gap: 8px; border-radius: 14px; background: #232323; color: #ffffff; text-decoration: none; font-size: 16px; font-weight: 600">{ic("cam", 18, "#ffffff")}Сфотографироваться</a>'
         '<a href="Photo.dc.html" style="align-self: stretch; margin-top: 8px; height: 48px; display: flex; align-items: center; justify-content: center; border-radius: 13px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 15px; font-weight: 600">Выбрать из галереи</a>'
         '<a href="ProfileNoPhoto.dc.html" style="margin-top: 10px; display: flex; align-items: center; min-height: 44px; color: #6b5e64; text-decoration: none; font-size: 14px">Удалить фото</a></section>')
save('ProfilePhoto', 'Профиль: фото для примерки', TOP + [tcard(), trust, daily], extra=sheet)
# 15г · данные и приватность: согласия по целям, отзыв с последствиями
def consent(t, sub, on=True, first=False):
    return (f'<div style="display: flex; align-items: center; gap: 12px; padding: 12px 14px; {"" if first else "border-top: 1px solid #e6d6dc;"}">'
            f'<span style="flex: 1; display: flex; flex-direction: column; gap: 2px"><b style="font-size: 15px; line-height: 20px; font-weight: 600">{t}</b>'
            f'<span style="font-size: 13px; line-height: 18px; color: #6b5e64">{sub}</span></span>{switch(on)}</div>')
def cons(photo_on=True):
    return ('<div style="margin-top: 12px; background: #fdf7f9; border: 1px solid #e6d6dc; border-radius: 16px; overflow: hidden">'
            + consent('Примерка на моём фото', 'Фото уходит сервису примерки за рубежом. Выключишь, и примерки остановятся, а фото удалим у нас.', on=photo_on, first=True)
            + consent('Сервисы за рубежом', 'Стилист, распознавание вещей и доставка уведомлений через Google и Apple. Выключишь, и они перестанут работать.')
            + consent('Геолокация', 'Город по местоположению. Без неё выберешь город сама.', on=False)
            + consent('Telegram', 'Код входа и сообщения в боте.') + '</div>')
# гейты 15.10: строку «Удалить фото для примерки» убрали (дубль выключателя примерки), текст подвала без «хранятся в России»
priv_rows = group([row('Запросить мои данные', '', 'ProfilePrivacy.dc.html', first=True)], 16)
PRIV = lambda photo_on=True: [navbar('Данные и приватность', 'Profile.dc.html'),
     '<p style="margin: 12px 4px 0; font-size: 14px; line-height: 20px; color: #6b5e64">Любое разрешение можно отозвать. Под каждым написано, что от этого изменится.</p>', cons(photo_on), priv_rows,
     '<p style="margin: 12px 4px 0; font-size: 13px; line-height: 18px; color: #6b5e64">Основная база и фото хранятся в России, часть данных по твоему согласию обрабатывают сервисы за рубежом. На запрос ответим в течение 10 рабочих дней.</p>']
save('ProfilePrivacy', 'Профиль: данные и приватность', PRIV())
# 15г′ · выключила примерку: подтверждение, потому что фото удаляется (гейты 15.10)
off = ('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.5)"></div>'
       '<section role="dialog" aria-label="Выключить примерку" style="position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
       '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
       '<b style="font-size: 20px; line-height: 26px">Выключить примерку и удалить фото?</b>'
       '<p style="margin: 10px 0 0; font-size: 15px; line-height: 21px">Образа на тебе по утрам не будет, «Сегодня» покажет образ вещами. Готовые примерки останутся.</p>'
       '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 20px">'
       '<a href="ProfileNoPhoto.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 14px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 15px; font-weight: 600">Выключить</a>'
       '<a href="ProfilePrivacy.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 14px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 15px; font-weight: 600">Не выключать</a></div></section>')
save('ProfilePrivacyOff', 'Профиль: выключить примерку', PRIV(photo_on=False), extra=off)
# 15д · документы
save('ProfileDocs', 'Профиль: документы', [navbar('Документы', 'Profile.dc.html'),
     group([row('Условия использования', first=True), row('Политика обработки данных'), row('Согласие на обработку персональных данных'),
            row('Оферта: примерки'), row('Как работают рекомендации')], 16)])
# 15е · удаление аккаунта: без давления, кнопки равного веса
dele = ('<div aria-hidden="true" style="position: absolute; inset: 0; background: rgba(20,17,19,.5)"></div>'
        '<section role="dialog" aria-label="Удаление аккаунта" style="position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 24px 34px; background: #fdf7f9; border-radius: 24px 24px 0 0; display: flex; flex-direction: column">'
        '<span aria-hidden="true" style="align-self: center; width: 36px; height: 4px; margin-bottom: 14px; border-radius: 2px; background: #d8c9cf"></span>'
        '<b style="font-size: 20px; line-height: 26px">Удаление аккаунта</b>'
        '<p style="margin: 10px 0 0; font-size: 15px; line-height: 21px">Пропадут фото для примерки, образы, Шкаф, сохранённое и неизрасходованные примерки.</p>'
        '<p style="margin: 8px 0 0; font-size: 14px; line-height: 20px; color: #6b5e64">Аккаунт отключится сразу. 30 дней его можно вернуть, войдя по этому номеру, но удалённое не вернётся. Часть записей храним дольше, где этого требует закон.</p>'
        '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 20px">'
        '<a href="Login.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 14px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 15px; font-weight: 600">Удалить аккаунт</a>'
        '<a href="ProfileBottom.dc.html" style="height: 56px; display: flex; align-items: center; justify-content: center; border-radius: 14px; box-shadow: inset 0 0 0 1.5px #e6d6dc; color: #272128; text-decoration: none; font-size: 15px; font-weight: 600">Не удалять</a></div></section>')
save('ProfileDelete', 'Профиль: удаление аккаунта', ['<div style="flex: none; display: flex; flex-direction: column; margin-top: -250px">' + '\n'.join(TOP + [tcard(), trust, daily, settings, privacy, footer]) + '</div>'], extra=dele)

# ---- дерево на холсте: под деревом ленты
src4 = open(os.path.join(here, 'flow4.py')).read()
f4 = {'__name__': 'f4', 'sys': sys}
exec(compile(src4[:src4.index('boards, order, positions')], 'f4', 'exec'), f4)
doc, card, Arrows, label, W, H, PC = f4['doc'], f4['card'], f4['Arrows'], f4['label'], f4['W'], f4['H'], f4['P']
S = lambda a, b, c: [('Что видит', a), ('Зачем', b), ('Дальше', c)]
ROWS = [
 ('Профиль: на ком и по каким меркам примеряю', [
   ('Profile', '15 · Профиль', S('Букву имени и имя, карточку примерки: её фото и рядом фигура, рост, верх, низ, обувь; «Образ на мне каждое утро»; город, уведомления (ведут в настройки телефона), Telegram, «Позвать подругу», «Написать нам»; «Данные и приватность».', 'Поправить то, из чего собирается образ на ней: фото и мерки первым делом.', 'Тап по фото: шторка фото (15в). По мерке: её шторка (15а). Вход по аватару на «Сегодня».')),
   ('ProfileBottom', '15′ · Низ профиля', S('Внизу «Данные и приватность» и «Документы» одной группой, «Выйти» строкой с номером входа, под ними по центру серым «Удалить аккаунт» и версия.', 'Редкие действия на месте, но без давления и красных кнопок.', '«Удалить аккаунт»: шторка 15е. «Документы»: 15д.')),
   ('ProfileNoPhoto', '15б · Фото нет', S('На месте фото пунктир «Фото в полный рост», незаполненные мерки с «Указать»; выключателя утреннего образа нет.', 'Без фото образа на ней нет: честно и без процентов заполненности.', 'Пунктир: съёмка, как на входе (шаги 3 → 3а → 4).'))]),
 ('Правка мерок: шторка по тапу на строку справа от фото', [
   ('ProfileEdit', '15а · Фигура', S('Тап по «Фигура»: строка подсвечена, снизу шторка с теми же 5 плитками, что в «Пока примеряю», подпись выбранной и «Не знаю».', 'Править мерку, только когда сама захотела; одна модель мерок на входе и в профиле.', 'Тап по плитке сохраняет и закрывает шторку, без «Готово». Тап мимо закрывает без изменений.')),
   ('ProfileEditHeight', '15а′ · Рост', S('Шторка «Рост»: крупно «165 см», та же сантиметровая лента, «Не знаю» и «Готово».', 'Та же лента, что на входе. Ленту листают, поэтому одна шторка с «Готово».', '«Готово»: значение в карточке сменилось.')),
   ('ProfileEditTop', '15а″ · Верх', S('Шторка «Размер верха»: XS…4XL в четыре колонки, выбран M, внизу вариант «Не знаю».', 'Размер, по которому подбираем и примеряем; большие размеры тоже есть.', 'Тап сохраняет и закрывает, значение в карточке сменилось.')),
   ('ProfileEditBottom', '15а‴ · Низ', S('Шторка «Размер низа»: 40…54, выбран 44, «Не знаю».', 'То же для низа.', 'То же.')),
   ('ProfileEditShoes', '15а⁗ · Обувь', S('Шторка «Размер обуви»: 35…42, выбран 38, «Не знаю».', 'Без мерки карточка обуви не может честно сказать «Твой размер есть» (владелец 15.10: добавить).', 'Тап сохраняет и закрывает.'))]),
 ('Что открывается из профиля', [
   ('ProfilePhoto', '15в · Фото для примерки', S('Шторка: крупное фото, «Подходит: видно с головы до обуви», «Сфотографироваться», «Выбрать из галереи», серым «Удалить фото».', 'Заменить фото, не ломая утренний образ: прежнее работает, пока новое не прошло проверку.', 'Удалить фото: профиль без фото (15б).')),
   ('ProfilePrivacy', '15г · Данные и приватность', S('Разрешения по целям с выключателями и тем, что изменится; «Запросить мои данные»; внизу где хранятся данные и срок ответа.', 'Отозвать согласие так же просто, как дать (152-ФЗ). Уведомления внутри «Сервисов за рубежом»: на сервере это одно согласие (D-131).', 'Выключила примерку: подтверждение 15г′. Тексты согласий правит владелец; на сервере нужен отзыв (сейчас только письмом).')),
   ('ProfilePrivacyOff', '15г′ · Выключить примерку', S('Шторка «Выключить примерку и удалить фото?»: что изменится, кнопки «Выключить» и «Не выключать» равного веса.', 'Выключатель удаляет фото, поэтому без подтверждения нельзя.', 'Выключить: фото удалено, профиль без фото (15б). Не выключать: обратно.')),
   ('ProfileDocs', '15д · Документы', S('Условия, политика, согласие на обработку ПД, оферта примерок, «Как работают рекомендации».', 'Документы доступны в приложении (сторы, 152-ФЗ, ст. 10.2-2 149-ФЗ).', 'Тап: текст документа.')),
   ('ProfileDelete', '15е · Удаление аккаунта', S('Шторка: что пропадёт (и неизрасходованные примерки), «отключится сразу», 30 дней аккаунт можно вернуть без удалённого (D-33), часть записей храним дольше по закону; кнопки «Удалить аккаунт» и «Не удалять» равного веса.', 'Без давления и тёмных приёмов; не обещать больше, чем делает мягкое удаление.', 'Удалить: выход на экран входа. Не удалять: обратно в профиль.'))]),
]
H_EDGES = [(0, 0, 'листает вниз')]
c = json.load(open(P + 'canvas.json')); b = c['boards']
ff = b['FlowFeed.dc.html']
FX, FY = -120, ff['y'] + ff['h'] + 520
tops = [FY + 300 + i * (H + 360) for i in range(len(ROWS))]
ncols = max(len(r) for _, r in ROWS)
FW = (ncols - 1) * PC + W + 300 + 24 + 240
FH = tops[-1] + H + 140 - FY
lx = lambda col: col * PC - FX
A, parts = Arrows(), []
parts.append(f'<div style="position: absolute; left: {lx(0)}px; top: 44px; width: 2600px; font-size: 19px; line-height: 26px; color: #b9a6ae">Профиль открывается по аватару на «Сегодня». Сверху карточка примерки (фото и мерки), ниже короткие строки и тихий подвал. Всё про Даром ушло (баллы, рейтинг, сделки, публичный профиль). Готовых фигур вместо своего фото нет. У каждого экрана справа: что видит, зачем, что дальше.</div>')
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
open(P + 'FlowProfile.dc.html', 'w').write(doc('Профиль: состояния', FW, FH, '#1f1b1e', '\n'.join(A.out + parts)))
b['FlowProfile.dc.html'] = {'x': FX, 'y': FY, 'w': FW, 'h': FH, 'title': 'Профиль: состояния'}
o = [x for x in c['order'] if x != 'FlowProfile.dc.html']
o.insert(o.index('Profile.dc.html'), 'FlowProfile.dc.html'); c['order'] = o
c['notes']['profile_tree'] = {'x': 0, 'y': FY - 260, 'text': 'Профиль: состояния', 'kind': 'title1', 'maxW': FW - 240}
json.dump(c, open(P + 'canvas.json', 'w'), ensure_ascii=False, indent=2)

# аватар на «Сегодня» ведёт в профиль
n = 0
for f in os.listdir(P):
    if not (f.startswith('Today') and f.endswith('.dc.html')): continue
    s = open(P + f).read()
    s2, k = re.subn(r'<button type="button" aria-label="Профиль"(.*?)</button>', r'<a href="Profile.dc.html" aria-label="Профиль"\1</a>', s, flags=re.S)
    if k: open(P + f, 'w').write(s2); n += k
print('tree at', FX, FY, FW, FH, _NEW, 'avatar links', n)
