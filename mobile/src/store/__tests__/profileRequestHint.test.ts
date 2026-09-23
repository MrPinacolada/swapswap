/* eslint-disable import/first -- `jest.mock` поднимается выше импортов; тот же приём, что в
   dailyLookPromo.test.ts и registerForPush.test.ts. */
/**
 * Флаг «первая заявка» для корешка (`requestHintSeen`): серверное поле `request_hint_seen` из
 * /users/me + сессионная защёлка `markRequestHintSeen`.
 *
 * Отдельной ручки нет: сервер ставит флаг сам на первой успешной заявке. Значит, `refresh()`
 * профиля, обогнавший запись, может привезти старый `false` — и корешок в той же сессии снова
 * объяснил бы «хозяйка увидит твой профиль» человеку, который заявку только что подал. Защёлка
 * на userId это гасит; смена аккаунта на устройстве её не наследует.
 */
jest.mock('../../api/users', () => ({
  getMe: jest.fn(),
  markFavoriteHintSeen: jest.fn(() => Promise.resolve()),
  markDailyLookPromoSeen: jest.fn(() => Promise.resolve()),
}));
jest.mock('../auth', () => ({
  useAuth: { getState: () => ({ setConsentRequired: () => undefined }) },
}));

import { useProfile } from '../profile';
import type { User } from '../../types/user';

const me = (over: Partial<User> = {}): User => ({
  id: 1,
  phone: '+79990000000',
  name: 'Аня',
  avatar_url: null,
  bio: null,
  rating: 5,
  deals_done: 0,
  city: 'Москва',
  district: 'Хамовники',
  consent_required: false,
  consent_version: null,
  tryon_consent: false,
  telegram_consent: false,
  public_hidden: false,
  shop_personalization_opt_out: false,
  ...over,
});

describe('requestHintSeen', () => {
  it('по умолчанию TRUE (fail-safe): до ответа /users/me «первой заявки» нет', () => {
    expect(useProfile.getState().requestHintSeen).toBe(true);
  });

  it('только явный false с сервера открывает показ; старый бэк без поля = «видел»', () => {
    useProfile.getState().applyUser(me({ request_hint_seen: false }));
    expect(useProfile.getState().requestHintSeen).toBe(false);
    useProfile.getState().applyUser(me({ request_hint_seen: true }));
    expect(useProfile.getState().requestHintSeen).toBe(true);
    useProfile.getState().applyUser(me({ request_hint_seen: false }));
    useProfile.getState().applyUser(me({})); // поля нет
    expect(useProfile.getState().requestHintSeen).toBe(true);
  });

  it('markRequestHintSeen: локально true, и отставший сервер того же юзера не воскрешает', () => {
    useProfile.getState().applyUser(me({ id: 7, request_hint_seen: false }));
    useProfile.getState().markRequestHintSeen();
    expect(useProfile.getState().requestHintSeen).toBe(true);
    // refresh() привёз старый false — сервер ещё не записал заявку.
    useProfile.getState().applyUser(me({ id: 7, request_hint_seen: false }));
    expect(useProfile.getState().requestHintSeen).toBe(true);
  });

  it('защёлка привязана к userId: другой аккаунт на устройстве её не наследует', () => {
    useProfile.getState().applyUser(me({ id: 7, request_hint_seen: false }));
    useProfile.getState().markRequestHintSeen();
    useProfile.getState().applyUser(me({ id: 8, request_hint_seen: false }));
    expect(useProfile.getState().requestHintSeen).toBe(false);
  });
});
