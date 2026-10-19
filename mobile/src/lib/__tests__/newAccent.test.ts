/**
 * Замок флага SWAP 2.0: до сборки 2.0 в прод-бандле флаг выключен (волна 0, §1.1). Тест читает
 * строку из исходника, как замки `SHOP_FEED_RELEASE`: переворот — осознанная правка вместе с
 * этим тестом, а не случайность.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { NEW_ACCENT, isNewAccentOffError } from '../newAccent';

const FLAG = readFileSync(join(__dirname, '..', 'newAccent.ts'), 'utf8');

describe('флаг 2.0', () => {
  it('выключен до сборки 2.0', () => {
    expect(NEW_ACCENT).toBe(false);
    expect(FLAG).toMatch(/^const NEW_ACCENT_RELEASE = false;$/m);
  });

  it('дев-переключатель живёт только под __DEV__', () => {
    expect(FLAG).toMatch(/__DEV__ && process\.env\.EXPO_PUBLIC_NEW_ACCENT === '1'/);
  });
});

describe('ответ «2.0 выключен»', () => {
  it('только 404 not_found', () => {
    expect(isNewAccentOffError({ status: 404, code: 'not_found' })).toBe(true);
    expect(isNewAccentOffError({ status: 404 })).toBe(true);
    expect(isNewAccentOffError({ status: 404, code: 'item_not_found' })).toBe(false);
    expect(isNewAccentOffError({ status: 500 })).toBe(false);
    expect(isNewAccentOffError({ status: 0 })).toBe(false);
    expect(isNewAccentOffError(null)).toBe(false);
  });
});
