import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

const KEY = 'swap.onboarding.seen';

/**
 * One-time post-auth interstitial gate. `seen` flips when the user finishes (or skips) the
 * onboarding slides. Persisted to AsyncStorage (B-10) so a returning user never re-sees it on a
 * cold start. `hydrated` gates the navigator until the persisted flag is read: onboarding shows
 * only when `hydrated && !seen`, so a returning user doesn't flash it while the read resolves.
 * The flag is a non-sensitive boolean → AsyncStorage (not SecureStore) is the right store
 * (license gate). No PII.
 *
 * ⚠️ Флаг привязан к УСТАНОВКЕ, а не к аккаунту — своего ключа у пользователя нет (id известен
 * только после логина, а решение нужно до первого кадра). Поэтому его сбрасывает auth-стор:
 * при регистрации нового номера и при выходе из сессии. Без этого первый прошедший онбординг
 * человек сжигал его для всех следующих на том же устройстве — новый юзер попадал сразу в ленту
 * и не узнавал ни про баллы, ни про слои (owner заметил на симуляторе 2026-08-06).
 */
interface OnboardingState {
  seen: boolean;
  hydrated: boolean;
  markSeen: () => void;
  /** Забыть, что онбординг видели: следующий вход на этом устройстве покажет его снова. */
  reset: () => void;
}

export const useOnboarding = create<OnboardingState>((set) => ({
  seen: false,
  hydrated: false,
  markSeen: () => {
    set({ seen: true });
    void AsyncStorage.setItem(KEY, '1');
  },
  reset: () => {
    // hydrated остаётся true: чтение уже состоялось, и обнулять его нельзя — навигатор на
    // !hydrated показывает сплэш, то есть экран моргнул бы на ровном месте.
    set({ seen: false });
    void AsyncStorage.removeItem(KEY);
  },
}));

// Hydrate once at module load.
void AsyncStorage.getItem(KEY)
  .then((v) => useOnboarding.setState({ seen: v === '1', hydrated: true }))
  .catch(() => useOnboarding.setState({ hydrated: true }));
