/**
 * Полоса в избранном: виньетка на 150 и с флагом SHOP_FEED, и без него. Стекла (`GlassBand`)
 * здесь нет (владелец 22.09: «в сохранённых размытие снизу не надо»): серверная полоса резана
 * под карточку колоды 4:5 и на 4:3 показывала не тот участок кадра, а 144 pt из ~290 — половина
 * карточки серой плитой. Замки по исходнику (jest без рендера, как в
 * `feed/__tests__/swipeCard.test.ts`).
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const read = (name: string): string => {
  const text = readFileSync(join(__dirname, '..', name), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const FEED_CARD = read('FavoriteFeedCard.tsx');
const ROW_CARD = read('FavoriteCard.tsx');
const TYPES = readFileSync(join(__dirname, '..', '..', '..', 'types', 'favorite.ts'), 'utf8');

describe('FavoriteFeedCard: виньетка, стекла нет', () => {
  it('виньетка на 150 всегда — без ветки по флагу', () => {
    expect(FEED_CARD).toMatch(/const VIGNETTE = require\('\.\.\/\.\.\/assets\/card-vignette\.png'\) as number;/);
    expect(FEED_CARD).toMatch(/const VIGNETTE_H = 150;/);
    expect(FEED_CARD).toMatch(/<Image source=\{VIGNETTE\} style=\{styles\.vignette\} resizeMode="stretch"/);
    expect(FEED_CARD).not.toMatch(/GlassBand|cardBand\(|GlassPicture|productPicture/);
    // Виньетка стоит ПОД скримом штампа (zIndex 4) и под инфо-полосой (zIndex 5): порядок в дереве.
    expect(FEED_CARD.indexOf('<Image source={VIGNETTE}')).toBeLessThan(FEED_CARD.indexOf('style={styles.scrim}'));
  });

  it('тема текста одна на все карточки — BAND.dark (владелец 21.09)', () => {
    // Раньше тема избранного выбиралась по цвету заливки первого кадра, как в ленте. Снято
    // вместе с адаптивностью в `CardChrome`: цвет подписи не меняется от карточки к карточке.
    expect(FEED_CARD).toMatch(/const band = BAND\.dark;/);
    expect(FEED_CARD).not.toMatch(/glassPlan|bandThemeFor|blurhashBandLuma/);
  });

  it('кроп фото сверху под флагом, blurhash-плейсхолдер — тем же кадром', () => {
    expect(FEED_CARD).toMatch(/contentPosition=\{cardPhotoPosition\(\)\}/);
    expect(FEED_CARD).toMatch(/blurhash=\{blurhash\}/);
  });

  it('никакого expo-blur и blur-вью', () => {
    expect(FEED_CARD).not.toMatch(/expo-blur|BlurView|nativeBlur|backdrop/i);
  });
});

describe('контракт избранного', () => {
  it('photo_blurhashes у сохранённой вещи — необязательное поле (бэк пока не шлёт)', () => {
    expect(TYPES).toMatch(/photo_blurhashes\?: \(string \| null\)\[\] \| null;/);
  });
});

describe('FavoriteCard (строка списка) не трогается', () => {
  it('виньетки там не было — и стекла нет', () => {
    expect(ROW_CARD).not.toMatch(/card-vignette|GlassBand|cardBand/);
  });
});
