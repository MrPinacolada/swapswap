/**
 * Коллаж мудборда (волна 5): куда ведёт «нарисовать», ключ повтора и тексты лимита и фото.
 */
import { collageRoute, faceSkipText, failureCopy, newReqId, nextDate } from '../moodCollage';
import type { StyleCollage, StyleCollageState } from '../../types/style';

jest.mock('../../api/style', () => ({ getCollage: jest.fn() }));
// Клиент тянет стор связи с `AppState`; здесь нужен только класс ошибки.
jest.mock('../../api/client', () => ({
  ApiClientError: class ApiClientError extends Error {
    status = 0;
  },
}));

function collage(over: Partial<StyleCollage> = {}): StyleCollage {
  return {
    build_id: 7,
    status: 'done',
    step: null,
    image_url: 'https://s3/c.jpg',
    width: 1248,
    height: 1872,
    face: false,
    face_skip: null,
    ai: true,
    stale: false,
    has_prev: false,
    error: null,
    gen_left: 2,
    gen_next_at: null,
    ...over,
  };
}

function state(over: Partial<StyleCollageState> = {}): StyleCollageState {
  return { collage: null, face_consent: false, has_body_photo: false, gen_left: 3, gen_next_at: null, ...over };
}

describe('collageRoute', () => {
  it('живая сборка — смотреть её, новую не ставить', () => {
    const r = collageRoute(state({ collage: collage({ status: 'building', step: 'draw' }) }), 'rebuild');
    expect(r).toEqual({ route: 'MoodBuild', params: { buildId: 7 } });
  });

  it('решения про фото ещё нет — сначала M10⁰', () => {
    expect(collageRoute(state({ face_consent: null }), 'first')).toEqual({
      route: 'MoodConsent',
      params: { trigger: 'first', reason: null },
    });
  });

  it('решение есть — сборка с ключом повтора', () => {
    const r = collageRoute(state({ face_consent: true }), 'meh', 'colors', 'abc12345-x');
    expect(r).toEqual({ route: 'MoodBuild', params: { trigger: 'meh', reason: 'colors', reqId: 'abc12345-x' } });
  });
});

describe('ключ повтора', () => {
  it('подходит серверу: 8–36 знаков, буквы, цифры, дефис', () => {
    for (let i = 0; i < 50; i += 1) {
      expect(newReqId()).toMatch(/^[A-Za-z0-9-]{8,36}$/);
    }
  });
});

describe('тексты', () => {
  it('дата — день и месяц словом', () => {
    expect(nextDate('2027-01-14T12:00:00Z')).toMatch(/^1[34] января$/);
    expect(nextDate('мусор')).toBeNull();
  });

  it('почему без её фото', () => {
    expect(faceSkipText(null)).toBeNull();
    expect(faceSkipText('child')).toContain('ребёнок');
    expect(faceSkipText('face')).toContain('не видно лица');
    expect(faceSkipText('many')).toContain('не только ты');
    expect(faceSkipText('none')).toContain('не получилось проверить');
  });

  it('сбой и пауза сервиса — разные экраны', () => {
    expect(failureCopy('unavailable').retry).toBe(false);
    expect(failureCopy('quality')).toEqual({
      title: 'Не собрался',
      body: 'Ответы сохранены, ничего заново отвечать не нужно.',
      retry: true,
    });
  });

  it('в текстах нет длинного тире', () => {
    const all = [
      faceSkipText('child'),
      faceSkipText('many'),
      failureCopy('unavailable').body,
      failureCopy(null).body,
    ].join(' ');
    expect(all).not.toContain('—');
  });
});
