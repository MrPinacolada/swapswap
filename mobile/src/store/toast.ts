import { create } from 'zustand';

/** 'default' = plain error/confirmation (tap dismisses). 'action' = tappable high-salience toast
 * (B-35 incoming-request signal): distinct visual treatment + a tap that runs `onPress`, not just
 * dismiss. */
export type ToastVariant = 'default' | 'action';

/** A single transient toast for errors / confirmations (network, rate-limit, claim races) and the
 * B-35 actionable incoming-request nudge. Single-slot on purpose: a new toast replaces the current
 * one, so a burst naturally coalesces (the persistent «Сделки» badge carries the real count). */
interface ToastState {
  message: string | null;
  key: number;
  variant: ToastVariant;
  onPress: (() => void) | null;
  show: (message: string, opts?: { variant?: ToastVariant; onPress?: () => void }) => void;
  clear: () => void;
}

let seq = 0;

export const useToast = create<ToastState>((set) => ({
  message: null,
  key: 0,
  variant: 'default',
  onPress: null,
  show: (message, opts) => {
    seq += 1;
    set({ message, key: seq, variant: opts?.variant ?? 'default', onPress: opts?.onPress ?? null });
  },
  clear: () => set({ message: null, variant: 'default', onPress: null }),
}));
