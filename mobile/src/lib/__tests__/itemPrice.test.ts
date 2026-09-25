import { parsePrice, priceCeiling } from '../itemPrice';
import type { Item } from '../../types/item';

// D-150: цена вводится числом от 1 до шкалы D-02; ноль нельзя (владелец 2026-09-24).
describe('parsePrice', () => {
  it('принимает целые от 1 до потолка', () => {
    expect(parsePrice('1', 9)).toBe(1);
    expect(parsePrice(' 5 ', 9)).toBe(5);
    expect(parsePrice('9', 9)).toBe(9);
  });
  it('отклоняет ноль, выше потолка, пусто и мусор', () => {
    for (const raw of ['0', '10', '', '-3', '4.5', 'abc', '1234567']) {
      expect(parsePrice(raw, 9)).toBeNull();
    }
  });
});

describe('priceCeiling', () => {
  const base = { price_points: 4 } as Item;
  it('потолок — цена по шкале, если бэк её прислал', () => {
    expect(priceCeiling({ ...base, system_price_points: 9 })).toBe(9);
  });
  it('старый бэк без шкалы — текущая цена', () => {
    expect(priceCeiling(base)).toBe(4);
    expect(priceCeiling({ ...base, system_price_points: null })).toBe(4);
  });
});
