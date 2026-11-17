import { limitCopy as rawCopy, whenWords } from '../limitSheet';
import type { Features } from '../../types/features';

/** Заголовки держат неразрывный пробел после предлога; в ожиданиях пишем обычный. */
const limitCopy = (...a: Parameters<typeof rawCopy>) => {
  const c = rawCopy(...a);
  return c ? { ...c, title: c.title.replace(/\u00a0/g, ' ') } : c;
};

// Понедельник, 16 ноября 2026, полдень по устройству.
const NOW = new Date(2026, 10, 16, 12, 0);

function features(over: Partial<Features>): Features {
  return {
    plan: 'free',
    period_end: null,
    look_left: 0,
    look_next_at: null,
    on_me_openings_left: 0,
    wall: false,
    wall_tomorrow: false,
    tryon_left: 0,
    tryon_total: 2,
    tryon_sign_left: 0,
    access_on: true,
    ...over,
  } as Features;
}

describe('whenWords', () => {
  it('says tomorrow, a weekday within a week and a date beyond', () => {
    expect(whenWords('2026-11-17', NOW)).toBe('завтра');
    expect(whenWords('2026-11-22', NOW)).toBe('в воскресенье');
    expect(whenWords('2026-11-23', NOW)).toBe('в следующий понедельник');
    expect(whenWords('2026-11-23', new Date(2026, 10, 18, 12))).toBe('в понедельник');
    expect(whenWords('2026-11-18', NOW)).toBe('в среду');
    expect(whenWords('2026-11-17', NOW)).not.toBe('во вторник');
    expect(whenWords(new Date(2026, 11, 3, 9).toISOString(), NOW)).toBe('3 декабря');
  });

  it('gives nothing for today, the past and garbage', () => {
    expect(whenWords('2026-11-16', NOW)).toBeNull();
    expect(whenWords('2026-11-10', NOW)).toBeNull();
    expect(whenWords('nope', NOW)).toBeNull();
  });
});

describe('limitCopy', () => {
  it('free try-ons: date from the 30-day window, ask to save an unsaved item', () => {
    const f = features({
      tryon_next_at: new Date(2026, 11, 3, 9).toISOString(),
    });
    const c = limitCopy('tryon', f, { unsavedItem: true }, NOW);
    expect(c?.title).toBe('Примерки снова будут 3 декабря');
    expect(c?.sub).toBe('Сохрани вещь сердцем, чтобы примерить её тогда.');
    expect(c?.canOpen).toBe(true);
    expect(limitCopy('tryon', f, {}, NOW)?.sub).toBeNull();
  });

  it('keeps the preposition with the day', () => {
    const c = rawCopy('look', features({ look_on_me_next_at: '2026-11-23' }), {}, NOW);
    expect(c?.title).toBe('Новый образ на тебе в\u00a0следующий понедельник');
  });

  it('free look on photo: next Monday, the take-item link only while the weekly reward is open', () => {
    const f = features({
      look_on_me_next_at: '2026-11-23',
      look_bonus_open: true,
    });
    const c = limitCopy('look', f, {}, NOW);
    expect(c?.title).toBe('Новый образ на тебе в следующий понедельник');
    expect(c?.takeItem).toBe(true);
    expect(c?.sub).toContain('снимешь свою вещь');
    const taken = limitCopy('look', { ...f, look_bonus_open: false }, {}, NOW);
    expect(taken?.takeItem).toBe(false);
    expect(taken?.sub).toBeNull();
  });

  it('paid look budget: Basic can open now, Pro only waits', () => {
    const next = new Date(2026, 10, 23, 9).toISOString();
    expect(limitCopy('look', features({ plan: 'basic', look_next_at: next }), {}, NOW)).toMatchObject({
      title: 'Новые образы на тебе будут в следующий понедельник',
      canOpen: true,
      takeItem: false,
    });
    expect(limitCopy('look', features({ plan: 'pro', look_next_at: next }), {}, NOW)?.canOpen).toBe(false);
  });

  it('no date means no sheet: paid try-ons stay on the access screen', () => {
    expect(limitCopy('tryon', features({ plan: 'basic', tryon_next_at: '2026-12-03' }), {}, NOW)).toBeNull();
    expect(limitCopy('tryon', features({}), {}, NOW)).toBeNull();
    expect(limitCopy('look', null, {}, NOW)).toBeNull();
  });

  it('daily guard: everyone free waits till tomorrow, even with own allowance left', () => {
    const f = features({
      free_paused: true,
      tryon_left: 2,
      look_on_me_next_at: null,
    });
    expect(limitCopy('tryon', f, {}, NOW)).toMatchObject({
      title: 'На сегодня примерки закончились у всех',
      sub: 'Завтра снова будут.',
      takeItem: false,
      canOpen: true,
    });
    expect(limitCopy('look', f, {}, NOW)?.title).toBe('На сегодня образы на тебе закончились у всех');
    expect(limitCopy('tryon', { ...f, plan: 'basic' }, {}, NOW)).toBeNull();
  });

  it('daily guard does not hide her own later date', () => {
    const f = features({ free_paused: true, look_on_me_next_at: '2026-11-20T00:00:00+03:00' });
    expect(limitCopy('look', f, {}, NOW)?.title).toBe('Новый образ на тебе в пятницу');
  });

  it('cash register off: no second exit', () => {
    const f = features({ tryon_next_at: '2026-12-03', access_on: false });
    expect(limitCopy('tryon', f, {}, NOW)?.canOpen).toBe(false);
  });
});
