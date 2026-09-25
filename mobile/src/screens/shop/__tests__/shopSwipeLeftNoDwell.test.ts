/**
 * Гейт 25.09 (S-LOG × D-60): `dwell_ms` скипа Shop уходит в журнал решений (`shop_interactions`,
 * рядом с `user_id`). Если то же число поедет и в событие `client:shop_swipe_left`, которое сервер
 * пишет с `session_id` = `subid` партнёрской ссылки, пара subid → человек восстанавливается одним
 * джойном по значению. Сервер поле тоже срезает, но клиент не должен его слать вовсе.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const SCREEN = readFileSync(join(__dirname, '..', 'ShopFeedScreen.tsx'), 'utf8');

describe('client:shop_swipe_left', () => {
  it('уходит без времени просмотра', () => {
    const calls = SCREEN.match(/track\(\s*'client:shop_swipe_left'[^)]*\)/g) ?? [];
    expect(calls.length).toBeGreaterThan(0);
    for (const call of calls) {
      expect(call).not.toMatch(/dwell/i);
    }
  });
});
