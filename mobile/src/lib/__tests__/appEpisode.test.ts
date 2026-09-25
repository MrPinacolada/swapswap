/**
 * I2 (план ленты 25.09): граница эпизода D-60 — только настоящий фон. На iOS `inactive`
 * (шторка пунктов управления, звонок, баннер) не должен начинать новый эпизод: иначе
 * `session_seq` ленты рвётся, а счётчики свайпов обнуляются, не уехав в `client:session_end`.
 */
import { EpisodeBoundary } from '../appEpisode';

describe('EpisodeBoundary', () => {
  it('iOS: active → inactive → active — эпизод тот же', () => {
    const b = new EpisodeBoundary();
    expect(b.onChange('inactive')).toBeNull();
    expect(b.onChange('active')).toBeNull();
  });

  it('фон → возврат: конец и начало ровно по разу', () => {
    const b = new EpisodeBoundary();
    expect(b.onChange('inactive')).toBeNull(); // iOS проходит через inactive по пути в фон
    expect(b.onChange('background')).toBe('end');
    expect(b.onChange('inactive')).toBeNull();
    expect(b.onChange('active')).toBe('start');
    expect(b.onChange('active')).toBeNull(); // повтор события ничего не рвёт
  });

  it('Android: active ↔ background без inactive', () => {
    const b = new EpisodeBoundary();
    expect(b.onChange('background')).toBe('end');
    expect(b.onChange('background')).toBeNull(); // дубль фона — не второй итог эпизода
    expect(b.onChange('active')).toBe('start');
  });

  it('холодный старт: первый active без фона — не новый эпизод', () => {
    expect(new EpisodeBoundary().onChange('active')).toBeNull();
  });
});
