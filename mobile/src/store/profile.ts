import { create } from 'zustand';

import { getMe } from '../api/users';

/** The signed-in user's profile bits the feed needs (district for geo-fallback). `loaded`
 * gates the geo-denied banner so it doesn't flash before the profile arrives. */
interface ProfileState {
  district: string | null;
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
}

export const useProfile = create<ProfileState>((set) => ({
  district: null,
  loaded: false,
  refresh: async () => {
    try {
      const me = await getMe();
      set({ district: me.district, loaded: true });
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
}));
