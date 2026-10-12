/**
 * I2 (план ленты 25.09): граница эпизода D-60 — только настоящий фон. На iOS `inactive`
 * (шторка пунктов управления, звонок, баннер) не должен начинать новый эпизод: иначе
 * `session_seq` ленты рвётся, а счётчики свайпов обнуляются, не уехав в `client:session_end`.
 */
import { EPISODE_ID_RE, EpisodeBoundary, episodeStartFate } from '../appEpisode';

describe('EpisodeBoundary', () => {
  it('процесс поднят в фоне (iOS prewarm): первый выход на экран — начало захода', () => {
    const b = new EpisodeBoundary('background');
    expect(b.away).toBe(true);
    expect(b.onChange('inactive')).toBeNull();
    expect(b.onChange('active')).toBe('start');
    expect(b.away).toBe(false);
  });

  it('стартовое состояние неизвестно или на экране — заход уже идёт', () => {
    expect(new EpisodeBoundary().away).toBe(false);
    expect(new EpisodeBoundary('unknown').away).toBe(false);
    expect(new EpisodeBoundary('active').onChange('active')).toBeNull();
  });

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

describe('episodeStartFate (аналитика v2)', () => {
  it('токен на руках — шлём', () => {
    expect(episodeStartFate({ token: true, hydrated: true, signedIn: true })).toBe('send');
    // dev-автологин: токен есть с первого кадра, гидрации ждать незачем
    expect(episodeStartFate({ token: true, hydrated: false, signedIn: true })).toBe('send');
  });

  it('холодный старт: сессия ещё восстанавливается — ждём, а не теряем', () => {
    expect(episodeStartFate({ token: false, hydrated: false, signedIn: false })).toBe('wait');
  });

  it('сессия восстановлена без сети: токен приедет с первым рефрешем — ждём', () => {
    expect(episodeStartFate({ token: false, hydrated: true, signedIn: true })).toBe('wait');
  });

  it('сессии нет — выбрасываем: вход по коду позже заход без человека не воскрешает', () => {
    expect(episodeStartFate({ token: false, hydrated: true, signedIn: false })).toBe('drop');
  });
});

describe('EPISODE_ID_RE', () => {
  it('формат сервера: 8–64 символа из [A-Za-z0-9_-]', () => {
    expect(EPISODE_ID_RE.test('0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d')).toBe(true);
    expect(EPISODE_ID_RE.test('short')).toBe(false);
    expect(EPISODE_ID_RE.test('a'.repeat(65))).toBe(false);
    expect(EPISODE_ID_RE.test('with space 1234')).toBe(false);
  });
});
