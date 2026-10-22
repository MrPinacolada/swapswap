/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики моков читают
   переменные из замыкания. */
/**
 * Стор вкладки «Стиль» (21.10): данные прогреваются заранее и лежат на телефоне, а выход из
 * аккаунта стирает их — следующему человеку на устройстве чужой мудборд и знак не видеть.
 */
class FakeApiError extends Error {
  constructor(
    readonly code: string,
    readonly status = 400,
  ) {
    super(code);
  }
}

const getStyle = jest.fn();
const getStarsCard = jest.fn();
const getCollage = jest.fn();
const storage = new Map<string, string>();

jest.mock('../../api/client', () => ({ ApiClientError: FakeApiError }));
jest.mock('../../api/style', () => ({
  getStyle: (...a: unknown[]) => getStyle(...a),
  getStarsCard: (...a: unknown[]) => getStarsCard(...a),
  getCollage: (...a: unknown[]) => getCollage(...a),
}));
jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(storage.get(k) ?? null),
    setItem: (k: string, v: string) => Promise.resolve(void storage.set(k, v)),
    removeItem: (k: string) => Promise.resolve(void storage.delete(k)),
  },
}));

import { clearStyleTab, hydrateStyleTab, openStyleTab, useStyleTab } from '../styleTab';

const STYLE = { stage: 'built' } as never;
const CARD = { sign: 'capricorn' } as never;

beforeEach(() => {
  clearStyleTab();
  openStyleTab();
  storage.clear();
  jest.clearAllMocks();
  getCollage.mockRejectedValue(new FakeApiError('not_found', 404));
});

it('обновление кладёт мудборд и карту; «знака нет» — отдельным значением', async () => {
  getStyle.mockResolvedValueOnce(STYLE);
  getStarsCard.mockRejectedValueOnce(new FakeApiError('no_sign'));
  await useStyleTab.getState().refresh();
  expect(useStyleTab.getState().style).toBe(STYLE);
  expect(useStyleTab.getState().stars).toBe('none');
});

it('сбой сети не стирает известное', async () => {
  useStyleTab.getState().setStars(CARD);
  getStyle.mockRejectedValueOnce(new TypeError('Network request failed'));
  getStarsCard.mockRejectedValueOnce(new TypeError('Network request failed'));
  await useStyleTab.getState().refresh();
  expect(useStyleTab.getState().stars).toBe(CARD);
});

it('холодный старт берёт последнее с телефона', async () => {
  storage.set('swap.style_tab.v1', JSON.stringify({ style: { stage: 'partial' }, stars: 'none' }));
  await hydrateStyleTab();
  expect(useStyleTab.getState().style).toEqual({ stage: 'partial' });
  expect(useStyleTab.getState().stars).toBe('none');
});

it('выход стирает и стор, и телефон; поздний ответ прошлого аккаунта не ложится', async () => {
  useStyleTab.getState().setStyle(STYLE);
  storage.set('swap.stars_card.v1', '{}');
  let release: (v: unknown) => void = () => undefined;
  getStyle.mockReturnValueOnce(new Promise((r) => (release = r)));
  getStarsCard.mockResolvedValueOnce(CARD);
  const late = useStyleTab.getState().refresh();
  clearStyleTab();
  release(STYLE);
  await late;
  expect(useStyleTab.getState().style).toBeNull();
  expect(useStyleTab.getState().stars).toBeNull();
  expect(storage.has('swap.style_tab.v1')).toBe(false);
  expect(storage.has('swap.stars_card.v1')).toBe(false);
});

it('после выхода экран не допишет данные прошлого аккаунта (security L-5)', async () => {
  clearStyleTab();
  useStyleTab.getState().setStyle(STYLE);
  useStyleTab.getState().setStars(CARD);
  await Promise.resolve();
  expect(useStyleTab.getState().style).toBeNull();
  expect(storage.has('swap.style_tab.v1')).toBe(false);
});

it('коллаж (волна 5): в стор, но не на телефон; 404 — «выключен»; выход стирает', async () => {
  const COLLAGE = { collage: { build_id: 1, status: 'done', image_url: 'https://s3/x?sig=1' } } as never;
  getStyle.mockResolvedValueOnce(STYLE);
  getStarsCard.mockResolvedValueOnce(CARD);
  getCollage.mockResolvedValueOnce(COLLAGE);
  await useStyleTab.getState().refresh();
  expect(useStyleTab.getState().collage).toBe(COLLAGE);
  // Подписанная ссылка живёт минуты — на телефон не пишется.
  expect(storage.get('swap.style_tab.v1') ?? '').not.toContain('sig=1');

  getStyle.mockResolvedValueOnce(STYLE);
  getStarsCard.mockResolvedValueOnce(CARD);
  await useStyleTab.getState().refresh();
  expect(useStyleTab.getState().collage).toBe('off');

  clearStyleTab();
  expect(useStyleTab.getState().collage).toBeNull();
});
