import { create } from 'zustand';

import { getMe } from '../api/users';

/** The signed-in user's profile bits the app needs: `district` (geo-fallback) and `userId`
 * (to tell whether the current user is the giver or receiver of a deal). `loaded` gates the
 * geo-denied banner so it doesn't flash before the profile arrives. */
interface ProfileState {
  userId: number | null;
  district: string | null;
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
}

export const useProfile = create<ProfileState>((set) => ({
  userId: null,
  district: null,
  loaded: false,
  refresh: async () => {
    try {
      const me = await getMe();
      set({ userId: me.id, district: me.district, loaded: true });
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
}));
