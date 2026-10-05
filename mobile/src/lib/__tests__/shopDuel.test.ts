/**
 * Карточка-дуэль в колоде Shop (05.10): когда встаёт, где ложится, и замки по исходнику — веер,
 * «Эту или эту», «Обе нравятся», без «Дальше» и без кнопок колоды.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { duelIndex, INSERT_GAP, wantsDuel } from '../shopDuel';

describe('когда встаёт дуэль', () => {
  it('первая с 5-го сердечка, вторая с 10-го, третьей нет', () => {
    expect(wantsDuel({ shown: 0, skipsInRow: 0 }, 4)).toBe(false);
    expect(wantsDuel({ shown: 0, skipsInRow: 0 }, 5)).toBe(true);
    // Нет пары на 5-м — пробуем дальше, слот не сгорает.
    expect(wantsDuel({ shown: 0, skipsInRow: 0 }, 7)).toBe(true);
    expect(wantsDuel({ shown: 1, skipsInRow: 0 }, 9)).toBe(false);
    expect(wantsDuel({ shown: 1, skipsInRow: 0 }, 10)).toBe(true);
    expect(wantsDuel({ shown: 2, skipsInRow: 0 }, 30)).toBe(false);
  });

  it('два пропуска подряд — в сессии дуэлей больше нет', () => {
    expect(wantsDuel({ shown: 1, skipsInRow: 2 }, 10)).toBe(false);
  });
});

describe('где ложится', () => {
  it('за карточкой, что уже выглядывает из стопки', () => {
    expect(duelIndex(7, null)).toBe(10);
  });

  it('не ближе пяти товаров к прошлой вставке', () => {
    expect(duelIndex(4, 6)).toBe(6 + INSERT_GAP);
    expect(duelIndex(20, 6)).toBe(23);
  });
});

const SRC = join(__dirname, '..', '..');
const read = (p: string) => readFileSync(join(SRC, p), 'utf8');

describe('замки по исходнику (владелец 05.10)', () => {
  const CARD = read('components/shop/ShopDuelCard.tsx');

  it('пара веером с кругом «или», «Обе нравятся»; строки «Эту» нет, подсказка пальцем', () => {
    expect(CARD).toMatch(/rotate: '-7deg'/);
    expect(CARD).toMatch(/rotate: '6deg'/);
    expect(CARD).toMatch(/both: 'Обе нравятся'/);
    expect(CARD).not.toMatch(/'Эту'|>Эту</);
    // Подсказка — палец, который нажимает на вещи (владелец 05.10); после выбора и при
    // «уменьшении движения» его нет.
    expect(CARD).toMatch(/name="gesture-tap"/);
    expect(CARD).toMatch(/\{hint && picked == null \? <TapHint /);
    expect(CARD).toMatch(/if \(reduced\) return null;/);
    expect(CARD).toMatch(/styles\.orRing/);
  });

  it('под вещью название, а не магазин', () => {
    const item = CARD.slice(CARD.indexOf('function FanItem'));
    expect(item.slice(0, item.indexOf('\n}\n'))).toMatch(/\{product\.title\}/);
  });

  it('на итоге «Передумала» вверху; проигравшая уходит из сохранённых только при уходе с итога', () => {
    expect(CARD).toMatch(/undo: 'Передумала'/);
    const store = read('store/shopDuel.ts');
    const gone = store.slice(store.indexOf('  gone: (dir) =>'));
    const body = gone.slice(0, gone.indexOf('\n  },\n'));
    expect(body).toMatch(/slot\.phase === 'result'[\s\S]*unfavoriteProduct\(loser\.id\)/);
    // Выбор сам по себе из сохранённых ничего не убирает: «Передумала» возвращает пару как была.
    const pick = store.slice(store.indexOf('  pick: (side, via) =>'), store.indexOf('  both: () =>'));
    expect(pick).not.toMatch(/unfavoriteProduct/);
  });

  it('на итоге нет «Дальше», а «В магазин» только с пометкой рекламы', () => {
    expect(CARD).not.toMatch(/label=["{']*Дальше|>Дальше</);
    expect(CARD).toMatch(/adLine != null \? \(/);
    expect(CARD).toMatch(/productOut\(product\.id, null, 'duel'\)/);
  });

  it('ни подсказок про свайп, ни слова «Реклама» над парой', () => {
    const pair = CARD.slice(CARD.indexOf('export function ShopDuelCard'), CARD.indexOf('function Fan('));
    expect(pair).not.toMatch(/Свайп|свайп|Реклама/);
  });

  it('пара приходит с сервера, свежие сердечки — параметром', () => {
    expect(read('api/shop.ts')).toMatch(/\/shop\/duel\?\$\{q\}/);
  });
});
