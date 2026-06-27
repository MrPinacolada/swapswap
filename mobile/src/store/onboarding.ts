import { create } from 'zustand';

/**
 * One-time post-auth interstitial gate. `seen` flips when the user finishes (or skips) the two
 * onboarding screens, so the Tabs render directly on the next sign-in within the session.
 *
 * ⚠️ Alpha limitation (D-10): there's no persistence layer wired (AsyncStorage / SecureStore are
 * not dependencies yet, and adding one is out of Sprint 8 scope). So `seen` lives in memory and
 * resets on a cold app start — the interstitial reappears after a full relaunch, not on every
 * navigation. That's an accepted alpha trade-off; the moment a storage layer lands, persist
 * `seen` here (keyed per install) to make it truly once-per-install.
 */
interface OnboardingState {
  seen: boolean;
  markSeen: () => void;
}

export const useOnboarding = create<OnboardingState>((set) => ({
  seen: false,
  markSeen: () => set({ seen: true }),
}));
