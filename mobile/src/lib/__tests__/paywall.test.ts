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

import { openPaywall } from '../paywall';

const nav = {} as never;

beforeEach(() => {
  openAccess.mockClear();
  show.mockClear();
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
