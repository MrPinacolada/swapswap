/**
 * Карточка образа в колоде Shop (05.10, холст кадры 12–13): разбор ответа сервера и замки по
 * исходнику — без ✕ и ♥, одна кнопка «Примерить в гардеробе», после неё примерка в гардеробе.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { parseShopLookCard } from '../shopApi';

const product = (id: number) => ({
  id,
  title: `Вещь ${id}`,
  price: 3000,
  pictures: ['https://cdn/x.jpg'],
  store: { id: 1, name: 'Befree' },
  status: 'ACTIVE',
});

describe('разбор карточки образа', () => {
  it('берёт вещи с фото и известным видом', () => {
    const card = parseShopLookCard({
      title: 'Джинсы из сохранённых и одна вещь к ним',
      kicker: 'Собрали образ на четверг',
      temp: 9,
      signature: '-1,-2',
      members: [
        { slot: 'BOTTOM', kind: 'saved', product: product(1), photo_url: 'https://a', title: 'Джинсы' },
        { slot: 'TOP', kind: 'shop', product: product(2), photo_url: 'https://b', title: 'Джемпер' },
        { slot: 'TOP', kind: 'alien', photo_url: 'https://c', title: '?' },
      ],
    });
    expect(card?.members.map((m) => m.kind)).toEqual(['saved', 'shop']);
    expect(card?.temp).toBe(9);
  });

  it('меньше двух вещей или null — карточки нет', () => {
    expect(parseShopLookCard(null)).toBeNull();
    expect(
      parseShopLookCard({
        title: 't',
        signature: 's',
        members: [{ slot: 'TOP', kind: 'saved', product: product(1), photo_url: 'https://a', title: 'x' }],
      }),
    ).toBeNull();
  });
});

const SRC = join(__dirname, '..', '..');
const read = (p: string) => readFileSync(join(SRC, p), 'utf8');

describe('замки по исходнику (владелец 05.10)', () => {
  it('одна кнопка «Примерить в гардеробе», метки «твой / из сохранённых / из Shop»', () => {
    const view = read('components/shop/ShopLookCardView.tsx');
    expect(view).toMatch(/cta: 'Примерить в гардеробе'/);
    expect(view).toMatch(/own: 'твой'/);
    expect(view).toMatch(/saved: 'из сохранённых'/);
    expect(view).toMatch(/shop: NEW_ACCENT \? 'из магазина' : 'из Shop'/);
    // Подсказок про свайп на карточке нет (владелец 05.10): ни в текстах, ни в копии.
    expect(view).not.toMatch(/<Text[^>]*>[^<{]*[Сс]вайп|: '[^']*[Сс]вайп/);
  });

  it('после «Примерить» — конструктор образа с автозапуском примерки', () => {
    const screen = read('screens/shop/ShopFeedScreen.tsx');
    expect(screen).toMatch(/rootNav\.navigate\('LookComposer', \{ lookId: look_id, autoTryOn: true \}\)/);
    const composer = read('screens/wardrobe/LookComposerScreen.tsx');
    expect(composer).toMatch(/if \(!autoTryOn \|\| autoFired\.current \|\| preparing\) return;/);
    // Пока вещи готовятся (сырой кадр магазина), сцена под вуалью, а «Примерить» не нажимается.
    expect(composer).toMatch(/Готовим вещи к примерке/);
    expect(composer).toMatch(/disabled=\{saving \|\| preparing\}/);
    expect(composer).toMatch(/PREP_MAX_MS = 90_000/);
  });

  it('не раньше 8-й карточки и без гардероба не встаёт', () => {
    const store = read('store/shopLook.ts');
    expect(store).toMatch(/LOOK_AFTER_CARDS = 8/);
    expect(store).toMatch(/if \(!WARDROBE_ENABLED\) return;/);
  });
});

describe('экран образа из пуша (07.10)', () => {
  const read = (p: string) => readFileSync(join(__dirname, '..', '..', p), 'utf8');

  it('пуш «Новый образ» открывает экран, а не ленту', () => {
    const runtime = read('lib/pushRuntime.ts');
    expect(runtime).toMatch(/case 'shopLook':[\s\S]{0,400}?navigationRef\.navigate\('ShopLook'\);/);
    expect(read('store/shopLook.ts')).not.toMatch(/requestNow/);
    expect(read('navigation/RootNavigator.tsx')).toMatch(/name="ShopLook" component=\{ShopLookScreen\}/);
  });

  it('одна кнопка «Примерить в гардеробе», переход в конструктор с автопримеркой', () => {
    const screen = read('screens/shop/ShopLookScreen.tsx');
    expect(screen).toMatch(/label=\{LOOK_COPY\.cta\}/);
    expect(screen).toMatch(/nav\.replace\('LookComposer', \{ lookId: look_id, autoTryOn: true \}\)/);
    // Уход в магазин — только с экрана товара, где есть пометка рекламы (D-0.31).
    expect(screen).not.toMatch(/['"]В магазин['"]|out_url|shopOut/);
    expect(screen).toMatch(/nav\.navigate\('ShopProduct'/);
  });
});
