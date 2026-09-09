import { create } from 'zustand';

/** 'default' = plain error/confirmation (tap dismisses). 'action' = tappable high-salience toast
 * (B-35 incoming-request signal): distinct visual treatment + a tap that runs `onPress`, not just
 * dismiss. 'undo' = отмена только что сделанного (разбор гардероба, D-137): тоже тап → `onPress`,
 * но на графите и со стрелкой отмены — роза здесь значила бы «беру чужое», а шеврон «вперёд»
 * обучен вести в другой экран (гейт UX 2026-09-08). */
export type ToastVariant = 'default' | 'action' | 'undo';

/** Окно отмены для Undo-тостов (§4 п.6 wardrobe-home-variants.md: «Любое решение отменяется одним
 *  тапом Undo-тостом (5 с, «Отменить»)»). Дефолтные 4.5 с у action-тоста заведены под другой
 *  сценарий — «загляни в Сделки», где ничего не сгорает; здесь за окном стоит решение, которое
 *  человек уже не вернёт. */
export const UNDO_TOAST_MS = 5000;

/** A single transient toast for errors / confirmations (network, rate-limit, claim races) and the
 * B-35 actionable incoming-request nudge. Single-slot on purpose: a new toast replaces the current
 * one, so a burst naturally coalesces (the persistent «Сделки» badge carries the real count). */
interface ToastState {
  message: string | null;
  key: number;
  variant: ToastVariant;
  onPress: (() => void) | null;
  /** Своё окно жизни, мс. `null` — дефолт хоста (см. `AppToast`). Переопределяется точечно и
   *  только вверх: тост, который надо УСПЕТЬ нажать, живёт дольше того, который просто сообщает. */
  durationMs: number | null;
  show: (
    message: string,
    opts?: { variant?: ToastVariant; onPress?: () => void; durationMs?: number },
  ) => void;
  clear: () => void;
}

let seq = 0;

export const useToast = create<ToastState>((set) => ({
  message: null,
  key: 0,
  variant: 'default',
  onPress: null,
  durationMs: null,
  show: (message, opts) => {
    seq += 1;
    set({
      message,
      key: seq,
      variant: opts?.variant ?? 'default',
      onPress: opts?.onPress ?? null,
      durationMs: opts?.durationMs ?? null,
    });
  },
  clear: () => set({ message: null, variant: 'default', onPress: null, durationMs: null }),
}));
