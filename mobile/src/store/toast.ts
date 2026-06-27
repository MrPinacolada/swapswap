import { create } from 'zustand';

/** A single transient toast for errors / confirmations (network, rate-limit, claim races). */
interface ToastState {
  message: string | null;
  key: number;
  show: (message: string) => void;
  clear: () => void;
}

let seq = 0;

export const useToast = create<ToastState>((set) => ({
  message: null,
  key: 0,
  show: (message) => {
    seq += 1;
    set({ message, key: seq });
  },
  clear: () => set({ message: null }),
}));
