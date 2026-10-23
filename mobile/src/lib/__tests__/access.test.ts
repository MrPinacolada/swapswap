import { accessLine, nextLine, tryonsLeft } from '../access';
import { routeForPush } from '../pushRouting';
import type { Features } from '../../types/features';

const base: Features = {
  plan: 'basic',
  period_end: '2026-11-12T10:00:00Z',
  look_left: 5,
  look_next_at: null,
  on_me_openings_left: null,
  wall: false,
  wall_tomorrow: false,
  tryon_left: 3,
  tryon_total: 4,
  tryon_sign_left: null,
  stylist_left: 60,
  video_left: 1,
  mood_rebuild_at: null,
  queue_priority: false,
  next_plan: null,
  next_starts_at: null,
  next_period_end: null,
  access_ends_soon: false,
  can_buy_ahead: true,
  tryon_wallet: 2,
  access_on: true,
  ended_plan: null,
  onboarding2_required: false,
};

describe('доступ на 30 дней (волна 6)', () => {
  it('статус без цены: тариф и дата', () => {
    expect(accessLine(base)).toBe('Basic до 12 ноября');
    expect(accessLine({ ...base, plan: 'free', period_end: null })).toBeNull();
  });

  it('оплаченный вперёд срок: тот же тариф без имени, другой — с именем', () => {
    expect(nextLine({ ...base, next_plan: 'basic', next_period_end: '2026-12-12T10:00:00Z' })).toBe(
      'Потом до 12 декабря',
    );
    expect(nextLine({ ...base, next_plan: 'pro', next_period_end: '2026-12-12T10:00:00Z' })).toBe(
      'Потом Pro до 12 декабря',
    );
    expect(nextLine(base)).toBeNull();
  });

  it('остаток примерок — бюджет плюс пакеты', () => {
    expect(tryonsLeft(base)).toBe(5);
  });

  it('пуши доступа ведут на «Сегодня» в 2.0', () => {
    for (const e of ['access:granted', 'access:ending', 'access:ended', 'access:revoked']) {
      expect(routeForPush(e, 1, { newAccent: true })).toEqual({ kind: 'today' });
      expect(routeForPush(e, 1, { newAccent: false })).toEqual({ kind: 'feed' });
    }
  });
});
