import { create } from 'zustand';

import { getBalance } from '../api/points';

/** Points balance shown in the Profile (ЛК, not the feed). `available` is spendable; `held`
 * is frozen by a live deal (AGREED/GIVER_CONFIRMED). Pulled on demand. */
interface PointsState {
  available: number | null; // null = not loaded yet
  held: number;
  committed: number; // D-97: занято живыми заявками — цифра, которую вычитает request-гард
  refresh: () => Promise<void>;
}

export const usePoints = create<PointsState>((set) => ({
  available: null,
  held: 0,
  committed: 0,
  refresh: async () => {
    try {
      const b = await getBalance();
      set({ available: b.available, held: b.held, committed: b.committed ?? 0 });
    } catch {
      // leave prior value; the view shows a dash until a later refresh succeeds
    }
  },
}));
