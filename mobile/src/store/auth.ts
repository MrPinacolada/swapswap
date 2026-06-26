import { create } from 'zustand';

import { setAccessToken } from '../api/client';
import type { TokenOut } from '../types/auth';

interface AuthState {
  accessToken: string | null;
  isNewUser: boolean;
  signedIn: boolean;
  setSession: (token: TokenOut) => void;
  signOut: () => void;
}

export const useAuth = create<AuthState>((set) => ({
  accessToken: null,
  isNewUser: false,
  signedIn: false,
  setSession: (token) => {
    setAccessToken(token.access_token);
    set({ accessToken: token.access_token, isNewUser: token.is_new_user, signedIn: true });
  },
  signOut: () => {
    setAccessToken(null);
    set({ accessToken: null, signedIn: false });
  },
}));
