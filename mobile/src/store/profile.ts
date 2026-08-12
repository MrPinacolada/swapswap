import { create } from 'zustand';

import { getMe, markFavoriteHintSeen as postFavoriteHintSeen } from '../api/users';
import type { User } from '../types/user';
import { useAuth } from './auth';

/** The signed-in user's profile. `district` drives the geo-fallback; `userId` tells whether the
 * current user is the giver or receiver of a deal. B-04 adds the public profile bits (name,
 * avatar, bio, rating, deals_done) the ProfileScreen renders + edits. `loaded` gates first paint
 * so nothing flashes before /users/me arrives. */
// Сессионная защёлка баннера «сердечко ≠ заявка»: после локального mark сервер может ещё
// отдавать false (POST в полёте или упал), и refresh() на фокусе воскресил бы показ в той же
// сессии. Привязана к userId, а не глобально — смена аккаунта на устройстве её не наследует.
let hintLatchUserId: number | null = null;

interface ProfileState {
  userId: number | null;
  name: string | null;
  avatarUrl: string | null;
  bio: string | null;
  rating: number | null;
  dealsDone: number | null;
  district: string | null;
  /** B-13/D-37 (Цель 5): try-on body-photo consent on file. The try-on flow shows the consent
   * step first when this is false; the grant endpoint returns a fresh User that flips it. */
  tryonConsent: boolean;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал. false → connectTelegram показывает
   * consent-чекпойнт перед выдачей link-токена. */
  telegramConsent: boolean;
  /** #41: opted out of the public profile → the settings toggle reflects it. */
  publicHidden: boolean;
  /** Баннер «сердечко ≠ заявка» (gates 2026-08-12). Default TRUE (fail-safe): пока /users/me
   * не ответил или бэк поля не шлёт, баннер не показываем — «не показать» дешевле, чем
   * показывать на каждом свайпе при рассинхроне. Сервер — единственный источник false. */
  favoriteHintSeen: boolean;
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
  /** Баннер показан: оптимистично гасим локально (single-flight на rapid-свайпах — set
   * синхронный) и репортим на бэк fire-and-forget. */
  markFavoriteHintSeen: () => void;
  /** Apply a fresh User after /users/me, a profile edit, or an avatar upload. */
  applyUser: (me: User) => void;
}

export const useProfile = create<ProfileState>((set, get) => ({
  userId: null,
  name: null,
  avatarUrl: null,
  bio: null,
  rating: null,
  dealsDone: null,
  district: null,
  tryonConsent: false,
  telegramConsent: false,
  publicHidden: false,
  favoriteHintSeen: true,
  loaded: false,
  refresh: async () => {
    try {
      get().applyUser(await getMe());
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
  markFavoriteHintSeen: () => {
    if (get().favoriteHintSeen) return;
    hintLatchUserId = get().userId;
    set({ favoriteHintSeen: true });
    // Фейл не откатываем: в этой сессии баннер уже показан, а на следующем старте сервер
    // (всё ещё false) даст показать снова — лучше редкий повтор, чем вечный незамеченный флаг.
    void postFavoriteHintSeen().catch(() => undefined);
  },
  applyUser: (me) => {
    set({
      userId: me.id,
      name: me.name,
      avatarUrl: me.avatar_url,
      bio: me.bio,
      rating: me.rating,
      dealsDone: me.deals_done,
      district: me.district,
      tryonConsent: me.tryon_consent,
      telegramConsent: me.telegram_consent,
      publicHidden: me.public_hidden,
      // Только явный false открывает показ; undefined (старый бэк) = «видел» (fail-safe);
      // локальная защёлка этой сессии бьёт отставший сервер.
      favoriteHintSeen: me.id === hintLatchUserId || me.favorite_hint_seen !== false,
      loaded: true,
    });
    // B-08: /users/me is the authoritative consent-gate source on every start/reconnect, so a
    // consent-version bump (or a returning session) re-shows or clears the gate reactively.
    useAuth.getState().setConsentRequired(me.consent_required);
  },
}));
