/**
 * Темп догрузки (план ленты Ф2: три оставшиеся карточки) и хвост колоды (UX-гейт волны C): пустая
 * дека в ожидании страницы рисует скелетон, а не конец ленты.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { DECK_PREFETCH_AT, deckNeedsMore, deckTailView } from '../deckTail';

describe('deckNeedsMore — просим при трёх оставшихся', () => {
  it('порог три, а не пять', () => {
    expect(DECK_PREFETCH_AT).toBe(3);
    expect(deckNeedsMore(10, 6)).toBe(false); // осталось 4
    expect(deckNeedsMore(10, 7)).toBe(true); // осталось 3
  });
});

describe('deckTailView — что рисует пустая дека', () => {
  it('страница в пути — скелетон, упала — «Повторить», дальше пусто — конец', () => {
    expect(deckTailView('more')).toBe('loading');
    expect(deckTailView('failed')).toBe('failed');
    expect(deckTailView('end')).toBe('end');
  });

  it('без пропа хвоста дека ведёт себя по-старому: пусто = конец', () => {
    expect(deckTailView(undefined)).toBe('end');
  });
});

describe('проводка деки магазинов (исходник)', () => {
  const deck = readFileSync(join(__dirname, '..', '..', 'components', 'shop', 'ShopSwipeDeck.tsx'), 'utf8');

  it('порог догрузки общий, пустая дека смотрит на хвост', () => {
    expect(deck).toContain('deckNeedsMore(products.length, cursor)');
    expect(deck).not.toMatch(/PREFETCH_AT = 5/);
    expect(deck).toMatch(/deckTailView\(tail\)/);
  });

  it('конец колоды — только на настоящем конце, не в ожидании страницы', () => {
    expect(deck).toMatch(/atEnd: divider == null && products\.length > 0 && tailView === 'end'/);
    expect(deck).toMatch(/if \(edge\.send\) onDeckEnd\?\.\(\);/);
  });
});
