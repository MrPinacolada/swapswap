import { create } from 'zustand';

import { getMe } from '../api/users';
import type { Fit } from '../types/onboarding';
import type { User } from '../types/user';
import { useAuth } from './auth';

/** Профиль вошедшей из `/users/me`. `loaded` держит первый кадр, чтобы ничего не мелькнуло до
 *  ответа. */
interface ProfileState {
  userId: number | null;
  name: string | null;
  /** Город из `/users/me`; `null` — профиль не отвечал либо город не определён. */
  city: string | null;
  district: string | null;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал. false → `connectTelegram` сначала берёт его. */
  telegramConsent: boolean;
  /** Волна 7: «Образ на мне каждое утро». */
  dailyOnMe: boolean;
  /** Волна 7: телефон для строки «Выйти» (маска) и мерки для сетки профиля. */
  phone: string | null;
  fit: Fit | null;
  /** Вход 2.0 (§2.1): пройти вход; `null` — сервер ещё не сказал. */
  onboarding2Required: boolean | null;
  /** Аккаунт моложе суток по серверу: только явный `onboarding_existing === false`. Default false
   *  (fail-safe): запасной показ образа из канала (tg-autopost §6.2 п. 4) без ответа не идёт. */
  accountNew: boolean;
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
  setFit: (fit: Fit) => void;
  /** Свежий User после `/users/me` или правки профиля. */
  applyUser: (me: User) => void;
}

const EMPTY = {
  userId: null,
  name: null,
  city: null,
  district: null,
  telegramConsent: false,
  dailyOnMe: true,
  phone: null,
  fit: null,
  onboarding2Required: null,
  accountNew: false,
  loaded: false,
} satisfies Partial<ProfileState>;

export const useProfile = create<ProfileState>((set, get) => ({
  ...EMPTY,
  refresh: async () => {
    try {
      get().applyUser(await getMe());
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
  setFit: (fit) => set({ fit }),
  applyUser: (me) => {
    // `features` и `fit` приходят только в GET /users/me; ответы PATCH/POST собраны без них. Их
    // отсутствие — «не прислали», а не «нет»: иначе выбор города геолокацией на ожидании входа
    // снимал вход (`onboarding2Required = null`), а мерки в профиле становились «Указать».
    const prev = get();
    set({
      userId: me.id,
      name: me.name,
      city: me.city,
      district: me.district,
      telegramConsent: me.telegram_consent,
      dailyOnMe: me.daily_on_me_enabled ?? true,
      phone: me.phone ?? null,
      fit: me.fit ?? prev.fit,
      onboarding2Required:
        typeof me.features?.onboarding2_required === 'boolean'
          ? me.features.onboarding2_required
          : prev.onboarding2Required,
      accountNew: me.onboarding_existing === false,
      loaded: true,
    });
    // B-08: `/users/me` — источник правды гейта согласий на каждом старте и переподключении.
    useAuth.getState().setConsentRequired(me.consent_required);
  },
}));

// Гейт 26.10, L-5: выход стирает профиль. Иначе следующий на устройстве до ответа `/users/me` видит
// чужие имя, телефон и мерки, а `onboarding2Required` прошлого аккаунта решает, пускать ли его
// во вход. Подписка здесь, а не вызов из `signOut`: профиль уже импортирует auth, обратный импорт
// замкнул бы цикл.
useAuth.subscribe((s, prev) => {
  if (prev.signedIn && !s.signedIn) useProfile.setState(EMPTY);
});
