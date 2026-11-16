const openAccess = jest.fn();
const show = jest.fn();
const state = {
  features: null as { access_on: boolean } | null,
  awaitingSince: null as number | null,
  refresh: jest.fn(),
};

jest.mock('../accessOpen', () => ({ openAccess: (...a: unknown[]) => openAccess(...a) }));
jest.mock('../../store/access', () => ({ useAccess: { getState: () => state } }));
jest.mock('../../store/toast', () => ({ useToast: { getState: () => ({ show }) } }));
const sheet = jest.fn();
jest.mock('../../store/limitSheet', () => ({ useLimitSheet: { getState: () => ({ show: sheet }) } }));
jest.mock('../payments', () => ({ fetchOpenNowFrom: () => Promise.resolve(49) }));

import { openLimit, openPaywall } from '../paywall';

const nav = {} as never;

beforeEach(() => {
  openAccess.mockClear();
  show.mockClear();
  sheet.mockClear();
  state.features = { access_on: true };
  state.awaitingSince = null;
  state.refresh.mockReset();
});

describe('openPaywall', () => {
  it('доступ продаётся — сразу экран, без тоста', async () => {
    await expect(openPaywall(nav, { trigger: 'mood' })).resolves.toBe(true);
    expect(openAccess).toHaveBeenCalledWith(nav, { trigger: 'mood' });
    expect(show).not.toHaveBeenCalled();
  });

  it('касса выключена или демо — вести некуда, решает вызывающий', async () => {
    state.features = { access_on: false };
    await expect(openPaywall(nav, { trigger: 'mood' })).resolves.toBe(false);
    expect(openAccess).not.toHaveBeenCalled();
  });

  it('только что ушла платить — не зовём платить снова', async () => {
    state.awaitingSince = Date.now() - 10_000;
    await expect(openPaywall(nav, { trigger: 'tryon_out' })).resolves.toBe(true);
    expect(openAccess).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledTimes(1);
  });

  it('отказалась на странице кассы — через пару минут экран снова открывается', async () => {
    state.awaitingSince = Date.now() - 180_000;
    await openPaywall(nav, { trigger: 'tryon_out' });
    expect(openAccess).toHaveBeenCalledTimes(1);
  });

  it('данных о доступе ещё нет — сначала спрашивает сервер', async () => {
    state.features = null;
    state.refresh.mockResolvedValueOnce({ access_on: true });
    await expect(openPaywall(nav, { trigger: 'stylist' })).resolves.toBe(true);
    expect(openAccess).toHaveBeenCalledTimes(1);
  });
});

describe('openLimit (SPEC-2, шаг 6)', () => {
  it('есть дата возврата — шторка с ценой вместо экрана доступа', async () => {
    const f = { plan: 'free', access_on: true, tryon_next_at: new Date(Date.now() + 3 * 86_400_000).toISOString() };
    state.refresh.mockResolvedValue(f);
    await expect(openLimit(nav, 'tryon', { unsavedItem: true })).resolves.toBe(true);
    expect(openAccess).not.toHaveBeenCalled();
    expect(sheet).toHaveBeenCalledTimes(1);
    const shown = sheet.mock.calls[0][0];
    expect(shown.title).toMatch(/^Примерки снова будут /);
    expect(shown.priceFrom).toBe(49);
    shown.openNow();
    await Promise.resolve();
    expect(openAccess).toHaveBeenCalledWith(nav, { trigger: 'tryon_out' });
  });

  it('даты нет — прежний экран доступа', async () => {
    state.refresh.mockResolvedValue({ plan: 'basic', access_on: true, tryon_next_at: null });
    await expect(openLimit(nav, 'tryon')).resolves.toBe(true);
    expect(sheet).not.toHaveBeenCalled();
    expect(openAccess).toHaveBeenCalledWith(nav, { trigger: 'tryon_out' });
  });
});
