import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

const KEY = 'swap.onboarding.seen';

/**
 * One-time post-auth interstitial gate. `seen` flips when the user finishes (or skips) the two
 * onboarding screens. Persisted to AsyncStorage (B-10) so it's truly once-per-install — a returning
 * user never re-sees it on a cold start. `hydrated` gates the navigator until the persisted flag is
 * read: onboarding shows only when `hydrated && !seen`, so a returning user doesn't flash it while
 * the read resolves. The flag is a non-sensitive boolean → AsyncStorage (not SecureStore) is the
 * right store (license gate). No PII.
 */
interface OnboardingState {
  seen: boolean;
  hydrated: boolean;
  markSeen: () => void;
}

export const useOnboarding = create<OnboardingState>((set) => ({
  seen: false,
  hydrated: false,
  markSeen: () => {
    set({ seen: true });
    void AsyncStorage.setItem(KEY, '1');
  },
}));

// Hydrate once at module load.
void AsyncStorage.getItem(KEY)
  .then((v) => useOnboarding.setState({ seen: v === '1', hydrated: true }))
  .catch(() => useOnboarding.setState({ hydrated: true }));
