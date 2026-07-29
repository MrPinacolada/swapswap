import { create } from 'zustand';

import { getMe } from '../api/users';
import type { User } from '../types/user';
import { useAuth } from './auth';

/** The signed-in user's profile. `district` drives the geo-fallback; `userId` tells whether the
 * current user is the giver or receiver of a deal. B-04 adds the public profile bits (name,
 * avatar, bio, rating, deals_done) the ProfileScreen renders + edits. `loaded` gates first paint
 * so nothing flashes before /users/me arrives. */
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
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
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
  loaded: false,
  refresh: async () => {
    try {
      get().applyUser(await getMe());
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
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
      loaded: true,
    });
    // B-08: /users/me is the authoritative consent-gate source on every start/reconnect, so a
    // consent-version bump (or a returning session) re-shows or clears the gate reactively.
    useAuth.getState().setConsentRequired(me.consent_required);
  },
}));
