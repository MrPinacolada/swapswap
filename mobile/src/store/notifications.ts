import { create } from 'zustand';

/** Giver-side realtime state: a transient toast for the latest `interest:created`, and a
 * count of unseen interests for the MyItems tab badge (cleared when that tab is opened). */
interface NotificationsState {
  unseenInterests: number;
  toast: { itemId: number; count: number; key: number } | null;
  onInterest: (itemId: number, count: number) => void;
  clearToast: () => void;
  markInterestsSeen: () => void;
}

export const useNotifications = create<NotificationsState>((set) => ({
  unseenInterests: 0,
  toast: null,
  onInterest: (itemId, count) =>
    set((s) => ({
      unseenInterests: s.unseenInterests + 1,
      toast: { itemId, count, key: s.unseenInterests + 1 },
    })),
  clearToast: () => set({ toast: null }),
  markInterestsSeen: () => set({ unseenInterests: 0 }),
}));
