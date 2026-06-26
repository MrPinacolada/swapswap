import { create } from 'zustand';

import { getBalance } from '../api/points';
import type { BalanceDetail } from '../types/interest';

/** Points balance the Feed header reads. `available` is spendable; `held` is frozen by
 * ACTIVE interests. Swipe/cancel responses carry the fresh balance, so we set it directly. */
interface PointsState {
  available: number | null; // null = not loaded yet
  held: number;
  refresh: () => Promise<void>;
  setBalance: (b: BalanceDetail) => void;
}

export const usePoints = create<PointsState>((set) => ({
  available: null,
  held: 0,
  refresh: async () => {
    try {
      const b = await getBalance();
      set({ available: b.available, held: b.held });
    } catch {
      // leave prior value; the header just shows a dash until a later refresh succeeds
    }
  },
  setBalance: (b) => set({ available: b.available, held: b.held }),
}));
