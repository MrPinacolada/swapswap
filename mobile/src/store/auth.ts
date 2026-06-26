import { create } from 'zustand';

import { setAccessToken } from '../api/client';
import { DEV } from '../dev';
import type { TokenOut } from '../types/auth';

interface AuthState {
  accessToken: string | null;
  isNewUser: boolean;
  signedIn: boolean;
  setSession: (token: TokenOut) => void;
  signOut: () => void;
}

const devToken = DEV.autoLoginToken; // dev harness — null in production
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
