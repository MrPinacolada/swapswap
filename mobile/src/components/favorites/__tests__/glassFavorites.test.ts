/**
 * Стекло в избранном (D-0.20, спек 08-ui-final §2.3 п. 17): сохранённые товары и вещи выглядят
 * одинаково, потому что `FavoriteFeedCard` под флагом `SHOP_FEED` ставит ту же `GlassBand`, что
 * карточка ленты. Без флага — прежняя виньетка на 150. Замки по исходнику (jest без рендера,
 * как в `feed/__tests__/swipeCard.test.ts`).
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cardBand } from '../../../lib/glassBand';

const read = (name: string): string => {
  const text = readFileSync(join(__dirname, '..', name), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const FEED_CARD = read('FavoriteFeedCard.tsx');
const ROW_CARD = read('FavoriteCard.tsx');
const TYPES = readFileSync(join(__dirname, '..', '..', '..', 'types', 'favorite.ts'), 'utf8');

describe('FavoriteFeedCard: та же полоса, что в ленте', () => {
  it('без флага — виньетка на 150, как сегодня', () => {
    expect(cardBand()).toBe('vignette');
    expect(FEED_CARD).toMatch(/const VIGNETTE = require\('\.\.\/\.\.\/assets\/card-vignette\.png'\) as number;/);
    expect(FEED_CARD).toMatch(/const VIGNETTE_H = 150;/);
    expect(FEED_CARD).toMatch(/<Image source=\{VIGNETTE\} style=\{styles\.vignette\} resizeMode="stretch"/);
  });

  it('с флагом — GlassBand из ленты в той же ветке, что виньетка без него', () => {
    expect(FEED_CARD).toMatch(/import \{ GlassBand \} from '\.\.\/feed\/GlassBand';/);
    const at = FEED_CARD.indexOf("{cardBand() === 'glass' ? (");
    expect(at).toBeGreaterThan(0);
    const block = FEED_CARD.slice(at, FEED_CARD.indexOf('{stamp != null ? (', at));
    // D-0.36: карточка стала союзной (вещь / товар), поэтому кадр приходит из `subject`: у вещи
    // серверной полосы нет (`picture: null`), у товара это `pictures_meta[0]`.
    expect(block).toMatch(
      /<GlassBand picture=\{picture\} blurhash=\{blurhash\} recyclingKey=\{`favorite-\$\{subject\.recyclingKey\}`\} \/>/,
    );
    expect(block).toMatch(/\) : \(\s*<Image source=\{VIGNETTE\}/);
    // Полоса стоит ПОД скримом штампа (zIndex 4) и под инфо-полосой (zIndex 5): порядок в дереве.
    expect(FEED_CARD.indexOf('<GlassBand')).toBeLessThan(FEED_CARD.indexOf('style={styles.scrim}'));
  });

  it('тема текста под стеклом — по цвету заливки; без флага прежний BAND.dark', () => {
    expect(FEED_CARD).toMatch(/const band = SHOP_FEED \? BAND\[glassPlan\(picture, blurhash\)\.theme\] : BAND\.dark;/);
    // У вещи серверной полосы не бывает: `glassPlan` для неё получает ровно тот же `null`, что и
    // до союза, — заливка по blurhash'у кадра.
    expect(FEED_CARD).toMatch(/picture: null,/);
    expect(FEED_CARD).toMatch(/blurhash: item\.photo_blurhashes\?\.\[0\] \?\? null,/);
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
