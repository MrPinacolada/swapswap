/* eslint-disable import/first -- `jest.mock` поднимается выше импортов (приём соседних тестов). */
/**
 * QA sign-off ветки shop-feed, линия «Мобилка», п.2/5/6: регрессия прода при РЕАЛЬНОМ
 * `SHOP_FEED = false` (константа не мокается). Соседние тесты (`feedModeServerSync`,
 * `onboardingSync`) мокают флаг включённым и проверяют механику; здесь проверяется, что с
 * выключенным флагом мостики из App.tsx ничего не подключают, сторы живут как до эпика, а
 * старый ответ `/users/me` без новых полей ничего не ломает.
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

const putFeedPosition = jest.fn<Promise<void>, [string]>(() => Promise.resolve());
const completeOnboarding = jest.fn(() => Promise.resolve({} as never));
const markHintSeen = jest.fn<Promise<void>, [string]>(() => Promise.resolve());
jest.mock('../../api/users', () => ({
  getMe: jest.fn(),
  putFeedPosition: (p: string) => putFeedPosition(p),
  completeOnboarding: () => completeOnboarding(),
  markHintSeen: (h: string) => markHintSeen(h),
  markFavoriteHintSeen: jest.fn(() => Promise.resolve()),
  markDailyLookPromoSeen: jest.fn(() => Promise.resolve()),
}));
const getFavoritesUnseen = jest.fn(() => Promise.resolve(3));
const markFavoritesSeen = jest.fn(() => Promise.resolve());
jest.mock('../../api/shop', () => ({
  getFavoritesUnseen: () => getFavoritesUnseen(),
  markFavoritesSeen: () => markFavoritesSeen(),
}));
const setConsentRequired = jest.fn();
jest.mock('../auth', () => ({
  useAuth: { getState: () => ({ setConsentRequired }) },
}));

import { shouldShowOnboarding } from '../../lib/onboardingV2';
import { SHOP_FEED } from '../../lib/shopFeed';
import { resetFeedPositionTouchedForTests, useFeedMode } from '../feedMode';
import { installFeedPositionSync } from '../feedModeSync';
import { useOnboarding } from '../onboarding';
import { installOnboardingSync } from '../onboardingSync';
import { useProfile } from '../profile';
import { useShop } from '../shop';
import type { User } from '../../types/user';

/** Ответ `/users/me` от бэка ДО эпика: ни `feed_position`, ни `hint_*`, ни `onboarding_*`. */
const oldMe = (over: Partial<User> = {}): User => ({
  id: 42,
  phone: '+79990000000',
  name: 'Аня',
  avatar_url: null,
  bio: 'привет',
  rating: 4.5,
  deals_done: 3,
  city: 'Казань',
  district: 'Вахитовский',
  consent_required: false,
  consent_version: '2026-08-01',
  tryon_consent: true,
  telegram_consent: false,
  public_hidden: false,
  favorite_hint_seen: false,
  request_hint_seen: true,
  daily_look_promo_due: true,
  feed_worn_filter_supported: false,
  ...over,
});

const flush = async (): Promise<void> => {
  for (let i = 0; i < 20; i++) await Promise.resolve();
};

beforeEach(() => {
  disk.clear();
  resetFeedPositionTouchedForTests();
  useFeedMode.setState({ feedPosition: 'free', kids: false });
  useOnboarding.setState({ seen: false, hydrated: true, v2DoneUserId: null, v2Confirmed: false });
  useShop.setState({ unseenCount: 0, pendingReturn: null, outSeq: 0 });
  putFeedPosition.mockClear();
  completeOnboarding.mockClear();
  markHintSeen.mockClear();
  getFavoritesUnseen.mockClear();
  markFavoritesSeen.mockClear();
});

// С 28.09 `SHOP_FEED_RELEASE` поднят (выкат Shop). Проверки «прод без Shop» ниже сторожат ОТКАТ:
// вернут `false` в lib/shopFeed — и они снова обязаны пройти как есть. При поднятом флаге они
// пропускаются: проверять поведение без Shop на бандле с Shop нечего.
const describeOff = SHOP_FEED ? describe.skip : describe;

describe('флаг', () => {
  it('поднят 28.09: блоки «без флага» ниже ждут отката', () => {
    expect(SHOP_FEED).toBe(true);
  });
});

describeOff('позиция ленты без флага (п.5)', () => {
  it('installFeedPositionSync ничего не подключает: смена ленты не уходит PUT-ом на сервер', () => {
    installFeedPositionSync();
    useFeedMode.getState().setFeedPosition('kids');
    useFeedMode.getState().setKids(false);
    useFeedMode.getState().setFeedPosition('main'); // без флага сворачивается в free
    expect(putFeedPosition).not.toHaveBeenCalled();
    // Иначе бэк с выключенным Shop ответил бы 422 shop_disabled на `kids`/`main`.
    expect(useFeedMode.getState().feedPosition).toBe('free');
  });

  it('серверный feed_position из /users/me не двигает стор ленты (подписки нет)', async () => {
    installFeedPositionSync();
    useFeedMode.getState().setFeedPosition('kids');
    resetFeedPositionTouchedForTests();
    useProfile.getState().applyUser(oldMe({ feed_position: 'main' }));
    await flush();
    expect(useProfile.getState().serverFeedPosition).toBe('main');
    expect(useFeedMode.getState().feedPosition).toBe('kids');
    expect(useFeedMode.getState().kids).toBe(true);
  });

  it('дефолт стора без флага — Даром (free), не Shop', () => {
    // Дефолт задаётся `defaultFeedPosition()` в момент создания стора; проверяем через
    // нормализацию неизвестного значения, которая падает в тот же дефолт.
    useFeedMode.getState().setFeedPosition('nope' as never);
    expect(useFeedMode.getState().feedPosition).toBe('free');
  });
});

describeOff('онбординг без флага (п.2/3)', () => {
  it('installOnboardingSync не ставит порт: completeV2 не шлёт POST /onboarding/complete', async () => {
    installOnboardingSync();
    useProfile.getState().applyUser(oldMe());
    useOnboarding.getState().completeV2(42);
    await flush();
    expect(completeOnboarding).not.toHaveBeenCalled();
    // Отметка ставится и остаётся на диске (страховка), сервер не подтверждает — это норма.
    expect(useOnboarding.getState().seen).toBe(true);
    expect(disk.get('swap.onboarding.seen')).toBe('1');
  });

  it('гейт навигатора решает только локальный seen: серверные поля игнорируются', () => {
    const base = { shopFeed: SHOP_FEED, hydrated: true, userId: 42, v2DoneUserId: null };
    expect(shouldShowOnboarding({ ...base, seen: false, onboardingRequired: false })).toBe(true);
    expect(shouldShowOnboarding({ ...base, seen: true, onboardingRequired: true })).toBe(false);
    expect(shouldShowOnboarding({ ...base, hydrated: false, seen: false, onboardingRequired: true })).toBe(false);
  });
});

describe('профиль на старом ответе /users/me (п.2)', () => {
  it('не падает и выставляет безопасные дефолты для новых полей', () => {
    expect(() => useProfile.getState().applyUser(oldMe())).not.toThrow();
    const p = useProfile.getState();
    expect(p.loaded).toBe(true);
    expect(p.userId).toBe(42);
    expect(p.serverFeedPosition).toBeNull();
    // fail-safe: подсказки «видел», тултипы не всплывут
    expect(p.hintShopSwitcherSeen).toBe(true);
    expect(p.hintFreeDiscSeen).toBe(true);
    expect(p.onboardingRequired).toBeNull();
    expect(p.onboardingExisting).toBe(false);
    expect(p.onboardingNeedsCity).toBe(false);
    expect(p.onboardingFacts).toBeNull();
  });

  it('прежние поля читаются как раньше', () => {
    useProfile.getState().applyUser(oldMe());
    const p = useProfile.getState();
    expect(p.district).toBe('Вахитовский');
    expect(p.tryonConsent).toBe(true);
    expect(p.favoriteHintSeen).toBe(false);
    expect(p.requestHintSeen).toBe(true);
    expect(p.dailyLookPromoDue).toBe(true);
    expect(p.wornFilterSupported).toBe(false);
    expect(setConsentRequired).toHaveBeenCalledWith(false);
  });

  it('мусор в новых полях (не булево / не строка) читается как «сервер не сказал»', () => {
    useProfile.getState().applyUser(
      oldMe({
        feed_position: 7 as never,
        onboarding_required: 'yes' as never,
        hint_shop_switcher_seen: null as never,
        onboarding_facts: null as never,
      }),
    );
    const p = useProfile.getState();
    expect(p.serverFeedPosition).toBeNull();
    expect(p.onboardingRequired).toBeNull();
    expect(p.hintShopSwitcherSeen).toBe(true);
    expect(p.onboardingFacts).toBeNull();
  });

  it('markHintSeen без явного false от сервера — no-op (ничего не шлём)', () => {
    useProfile.getState().applyUser(oldMe());
    useProfile.getState().markHintSeen('shop_switcher');
    useProfile.getState().markHintSeen('free_disc');
    expect(markHintSeen).not.toHaveBeenCalled();
  });
});

describeOff('счётчик непросмотренного без флага (п.6)', () => {
  it('markSeen / refreshUnseen молчат, dispatch работает локально, бейдж не рисуется', async () => {
    useShop.getState().dispatchUnseen({ type: 'optimistic_add' });
    useShop.getState().dispatchUnseen({ type: 'server', count: 4 });
    expect(useShop.getState().unseenCount).toBe(4);
    useShop.getState().markSeen();
    await useShop.getState().refreshUnseen();
    expect(markFavoritesSeen).not.toHaveBeenCalled();
    expect(getFavoritesUnseen).not.toHaveBeenCalled();
    // Без флага markSeen — no-op целиком: локальный счётчик тоже не трогается.
    expect(useShop.getState().unseenCount).toBe(4);
  });

  it('вход в аккаунт (applyUser) не дёргает /favorites/unseen', async () => {
    installFeedPositionSync();
    useProfile.getState().applyUser(oldMe());
    await flush();
    expect(getFavoritesUnseen).not.toHaveBeenCalled();
  });
});
