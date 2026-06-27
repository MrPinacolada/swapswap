import { create } from 'zustand';

import { setAccessToken, setAccountDeletedHandler } from '../api/client';
import type { TokenOut } from '../types/auth';

interface AuthState {
  accessToken: string | null;
  isNewUser: boolean;
  signedIn: boolean;
  setSession: (token: TokenOut) => void;
  signOut: () => void;
}

// Dev-only auto-login for the simulator loop: ONLY in dev builds (`__DEV__` is false in
// production) AND only if EXPO_PUBLIC_DEV_TOKEN is set (it isn't in any prod/CI build, and
// EXPO_PUBLIC_* are inlined at build time). No token in source; real auth is Phone/Code.
const devToken = __DEV__ ? (process.env.EXPO_PUBLIC_DEV_TOKEN ?? null) : null;
if (devToken) {
  setAccessToken(devToken);
}

export const useAuth = create<AuthState>((set) => ({
  accessToken: devToken,
  isNewUser: false,
  signedIn: devToken != null,
  setSession: (token) => {
    setAccessToken(token.access_token);
    set({ accessToken: token.access_token, isNewUser: token.is_new_user, signedIn: true });
  },
  signOut: () => {
    setAccessToken(null);
    set({ accessToken: null, signedIn: false });
  },
}));

// A 403 `account_deleted` from any authed call → force the session down. The deleted account
// can't recover, so we drop straight back to the consent/phone flow (RootNavigator switches on
// `signedIn`). Registered once at module load to avoid a client ↔ store import cycle.
setAccountDeletedHandler(() => useAuth.getState().signOut());
