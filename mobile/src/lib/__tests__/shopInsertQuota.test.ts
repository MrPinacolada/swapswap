/**
 * Потолки вставок в колоде Shop (владелец 05.10): не больше 2 вставок за сессию, образ не чаще раза
 * в день. «Дуэль» снята 15.10.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: { getItem: jest.fn(async () => null), setItem: jest.fn(async () => undefined) },
}));

import {
  __resetInsertDay,
  canLookToday,
  INSERTS_PER_SESSION,
  LOOK_PER_DAY,
  noteInsertShown,
} from '../shopInsertQuota';

beforeEach(() => __resetInsertDay());

describe('потолки дня', () => {
  it('числа владельца', () => {
    expect(INSERTS_PER_SESSION).toBe(2);
    expect(LOOK_PER_DAY).toBe(1);
  });

  it('образ — один в день', () => {
    expect(canLookToday()).toBe(true);
    noteInsertShown('look');
    expect(canLookToday()).toBe(false);
  });
});

describe('потолок сессии в ленте (замки по исходнику)', () => {
  const screen = readFileSync(
    join(__dirname, '..', '..', 'screens', 'shop2', 'ShopFeed2Screen.tsx'),
    'utf8',
  );

  it('обе вставки спрашивают один счётчик сессии', () => {
    expect(screen).toMatch(/insertSession\.current\.count < INSERTS_PER_SESSION/);
    expect(screen).toMatch(/noteShopHeart\(p, at, mode === 'feed' && canPlaceInsert\(\)\)/);
    expect((screen.match(/canPlace: canPlaceInsert/g) ?? []).length).toBe(1);
  });
});
