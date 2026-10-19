import { create } from 'zustand';

import { completeOnboarding, getOnboardingState } from '../api/onboarding';
import type { OnboardingState } from '../types/onboarding';
import { useProfile } from './profile';

/**
 * Состояние входа 2.0 (`08-wave1-spec.md` §2.1) — один источник для всех экранов стека входа:
 * шаг, сердца колоды, фото, статус примерки. Правду держит сервер (`GET /onboarding/state`),
 * здесь только последний ответ.
 */
interface Onboarding2State {
  state: OnboardingState | null;
  loading: boolean;
  failed: boolean;
  refresh: () => Promise<OnboardingState | null>;
  /** Вход закончен: версия 3 на сервере, профиль перечитан — корень сам снимет стек входа. */
  finish: () => Promise<void>;
}

export const useOnboarding2 = create<Onboarding2State>((set) => ({
  state: null,
  loading: false,
  failed: false,
  refresh: async () => {
    set({ loading: true, failed: false });
    try {
      const st = await getOnboardingState();
      set({ state: st, loading: false });
      return st;
    } catch {
      set({ loading: false, failed: true });
      return null;
    }
  },
  finish: async () => {
    await completeOnboarding();
    await useProfile.getState().refresh();
  },
}));
