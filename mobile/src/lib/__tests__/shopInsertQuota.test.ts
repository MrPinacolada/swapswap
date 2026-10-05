/**
 * Потолки вставок в колоде Shop (владелец 05.10): не больше 2 вставок за сессию, дуэль не больше
 * 2 в день, образ не чаще раза в день.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: { getItem: jest.fn(async () => null), setItem: jest.fn(async () => undefined) },
}));

import {
  __resetInsertDay,
  canDuelToday,
  canLookToday,
  DUEL_PER_DAY,
  INSERTS_PER_SESSION,
  LOOK_PER_DAY,
  noteInsertShown,
} from '../shopInsertQuota';

beforeEach(() => __resetInsertDay());

describe('потолки дня', () => {
  it('числа владельца', () => {
    expect(INSERTS_PER_SESSION).toBe(2);
    expect(DUEL_PER_DAY).toBe(2);
    expect(LOOK_PER_DAY).toBe(1);
  });

  it('дуэль — две в день, третьей нет', () => {
    expect(canDuelToday()).toBe(true);
    noteInsertShown('duel');
    expect(canDuelToday()).toBe(true);
    noteInsertShown('duel');
    expect(canDuelToday()).toBe(false);
  });

  it('образ — один в день; дуэли счёт образа не трогают', () => {
    noteInsertShown('duel');
    expect(canLookToday()).toBe(true);
    noteInsertShown('look');
    expect(canLookToday()).toBe(false);
  });
});

describe('потолок сессии в ленте (замки по исходнику)', () => {
  const screen = readFileSync(
    join(__dirname, '..', '..', 'screens', 'shop', 'ShopFeedScreen.tsx'),
    'utf8',
  );

  it('все три вставки спрашивают один счётчик сессии', () => {
    expect(screen).toMatch(/insertSession\.current\.count < INSERTS_PER_SESSION/);
    expect(screen).toMatch(/noteShopHeart\(product, askAt, canPlaceInsert\(\)\)/);
    expect((screen.match(/canPlace: canPlaceInsert/g) ?? []).length).toBe(2);
  });
});
