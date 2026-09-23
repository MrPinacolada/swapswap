/* eslint-disable import/first -- `jest.mock` поднимается выше импортов; приём
   profileRequestHint.test.ts / feedModeServerSync.test.ts. */
/**
 * Мостик `store/onboardingSync` (D-0.29): порт POST /users/me/onboarding/complete и повтор
 * неподтверждённого запроса на каждом чтении профиля, пока сервер не скажет
 * `onboarding_required = false`. Флаг в этом файле замокан включённым: без него мостик выходит
 * сразу (заперто по исходнику в navigation/__tests__/onboardingGate.test.ts).
 */
const disk = new Map<string, string>();

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(disk.get(k) ?? null),
    setItem: (k: string, v: string) => {
      disk.set(k, v);
      return Promise.resolve();
    },
    removeItem: (k: string) => {
      disk.delete(k);
      return Promise.resolve();
    },
  },
}));
jest.mock('../../lib/shopFeed', () => ({ SHOP_FEED: true }));
const completeOnboarding = jest.fn<Promise<User>, []>();
jest.mock('../../api/users', () => ({
  getMe: jest.fn(),
  completeOnboarding: () => completeOnboarding(),
  markFavoriteHintSeen: jest.fn(() => Promise.resolve()),
  markDailyLookPromoSeen: jest.fn(() => Promise.resolve()),
  markHintSeen: jest.fn(() => Promise.resolve()),
}));
jest.mock('../auth', () => ({
  useAuth: { getState: () => ({ setConsentRequired: () => undefined }) },
}));

import { useOnboarding } from '../onboarding';
import { installOnboardingSync } from '../onboardingSync';
import { useProfile } from '../profile';
import type { User } from '../../types/user';

const me = (over: Partial<User> = {}): User => ({
  id: 7,
  phone: '+79990000000',
  name: 'Аня',
  avatar_url: null,
  bio: null,
  rating: 5,
  deals_done: 0,
  city: null,
  district: null,
  consent_required: false,
  consent_version: null,
  tryon_consent: false,
  telegram_consent: false,
  public_hidden: false,
  shop_personalization_opt_out: false,
  onboarding_required: true,
  onboarding_existing: true,
  onboarding_needs_city: true,
  onboarding_facts: { items: 4, points: 20, deals: 2 },
  ...over,
});

const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

beforeAll(() => installOnboardingSync());

beforeEach(() => {
  disk.clear();
  completeOnboarding.mockReset();
  useOnboarding.setState({ seen: false, hydrated: true, v2DoneUserId: null, v2Confirmed: false });
  useProfile.setState({ loaded: false, userId: null, onboardingRequired: null });
});

describe('профиль читает признаки онбординга', () => {
  it('required/existing/needs_city/facts из /users/me; без полей — «сервер не сказал»', () => {
    useProfile.getState().applyUser(me());
    const p = useProfile.getState();
    expect(p.onboardingRequired).toBe(true);
    expect(p.onboardingExisting).toBe(true);
    expect(p.onboardingNeedsCity).toBe(true);
    expect(p.onboardingFacts).toEqual({ items: 4, points: 20, deals: 2 });

    useProfile.getState().applyUser(
      me({
        onboarding_required: undefined,
        onboarding_existing: undefined,
        onboarding_needs_city: undefined,
        onboarding_facts: undefined,
      }),
    );
    const q = useProfile.getState();
    expect(q.onboardingRequired).toBeNull();
    expect(q.onboardingExisting).toBe(false);
    expect(q.onboardingNeedsCity).toBe(false);
    expect(q.onboardingFacts).toBeNull();
  });
});

describe('POST /onboarding/complete через порт', () => {
  it('успех: ответ сервера ложится в профиль, отметка снята, установка подтверждена', async () => {
    useProfile.getState().applyUser(me());
    completeOnboarding.mockResolvedValueOnce(me({ onboarding_required: false }));
    useOnboarding.getState().completeV2(7);
    await flush();
    expect(completeOnboarding).toHaveBeenCalledTimes(1);
    expect(useProfile.getState().onboardingRequired).toBe(false);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    expect(useOnboarding.getState().v2Confirmed).toBe(true);
  });

  it('сеть упала: следующее чтение профиля с required=true повторяет запрос', async () => {
    useProfile.getState().applyUser(me());
    completeOnboarding.mockRejectedValueOnce(new Error('нет сети'));
    useOnboarding.getState().completeV2(7);
    await flush();
    expect(completeOnboarding).toHaveBeenCalledTimes(1);
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);

    completeOnboarding.mockResolvedValueOnce(me({ onboarding_required: false }));
    useProfile.getState().applyUser(me()); // старт/фокус: сервер всё ещё требует
    await flush();
    expect(completeOnboarding).toHaveBeenCalledTimes(2);
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
  });

  it('сервер уже знает (required=false): отметка снимается без запроса', async () => {
    useOnboarding.setState({ v2DoneUserId: 7 });
    useProfile.getState().applyUser(me({ onboarding_required: false }));
    await flush();
    expect(completeOnboarding).not.toHaveBeenCalled();
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    expect(useOnboarding.getState().v2Confirmed).toBe(true);
  });

  it('чужой аккаунт на той же установке отметку не трогает и не повторяет', async () => {
    useOnboarding.setState({ v2DoneUserId: 7 });
    useProfile.getState().applyUser(me({ id: 3, onboarding_required: false }));
    await flush();
    expect(completeOnboarding).not.toHaveBeenCalled();
    expect(useOnboarding.getState().v2DoneUserId).toBe(7);
  });

  it('после подтверждения сервер снова требует (сброс версии в базе) — отметка не мешает', () => {
    useOnboarding.setState({ v2DoneUserId: null, v2Confirmed: true });
    useProfile.getState().applyUser(me({ onboarding_required: true }));
    expect(useOnboarding.getState().v2DoneUserId).toBeNull();
    expect(completeOnboarding).not.toHaveBeenCalled();
  });
});
