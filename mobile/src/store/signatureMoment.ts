import { create } from 'zustand';

/** #37 / #13 — the two signature dopamine peaks of the funnel, surfaced as a full-screen ceremony
 * (see components/moment/SignatureMomentHost). These are the ONLY two moments allowed to fire
 * haptics.moment() (lib/haptics.ts reserves it for exactly these — «тебя выбрали» / «вещь дома»).
 *  - 'chosen'   → the RECEIVER was picked (WS deal:accepted, deep-rose). Once-per-deal decision
 *                 point with a CTA → always full-screen.
 *  - 'itemHome' → the GIVER's item was handed over + credited +N (WS deal:completed, give-green).
 *                 Frequency-capped (a declutter session settles several handovers in minutes). */
export type MomentKind = 'chosen' | 'itemHome';

export interface Moment {
  kind: MomentKind;
  dealId: number;
  /** itemHome only — the giver's +N CREDIT, taken straight from the `deal:completed` WS payload
   * (per-recipient, D-47/B-61). NEVER derive this from a points-balance delta — that races with
   * concurrent settlements; refreshPoints() syncs the balance separately (D-07). */
  credit?: number;
  /** Monotonic id so the host re-fires the haptic + entrance once per distinct moment. */
  key: number;
}

export type EnqueueResult = 'shown' | 'queued' | 'deduped' | 'downgraded';

// A full-screen #13 is capped: this persona bulk-declutters, so several handovers can settle within
// minutes (ux-gate #1). The first is the full ceremony; repeats inside the window return
// 'downgraded' so the caller shows a light toast instead of a 6s back-to-back takeover. #37 is never
// capped (once per deal, a real decision point).
const ITEMHOME_FULLSCREEN_WINDOW_MS = 3 * 60_000;
const MAX_QUEUE = 3;

interface MomentState {
  current: Moment | null;
  queue: Moment[];
  enqueue: (input: { kind: MomentKind; dealId: number; credit?: number }) => EnqueueResult;
  dismiss: () => void;
}

let seq = 0;
// Non-reactive bookkeeping (mirrors the toast store's module-level `seq`): the session dedupe set
// and the #13 cap don't drive any render, so they live outside zustand state. `celebrated` kills a
// re-delivered/duplicate frame across a WS reconnect (ux-gate #4) — a deal celebrates each kind at
// most once per session.
const celebrated = new Set<string>();
let lastItemHomeFullAt = 0;

export const useSignatureMoment = create<MomentState>((set, get) => ({
  current: null,
  queue: [],
  enqueue: ({ kind, dealId, credit }) => {
    const dedupeKey = `${kind}:${dealId}`;
    if (celebrated.has(dedupeKey)) return 'deduped';
    const now = Date.now();
    if (kind === 'itemHome' && now - lastItemHomeFullAt < ITEMHOME_FULLSCREEN_WINDOW_MS) {
      return 'downgraded';
    }
    const { current, queue } = get();
    // FIFO behind the live one; cap depth so a binge session doesn't chain-play many takeovers. Past
    // the cap the ceremony is dropped (points + status already landed via other paths) — and we do
    // NOT mark it celebrated, so it isn't permanently suppressed if it re-surfaces later.
    if (current != null && queue.length >= MAX_QUEUE) return 'deduped';
    celebrated.add(dedupeKey);
    if (kind === 'itemHome') lastItemHomeFullAt = now;
    seq += 1;
    const moment: Moment = { kind, dealId, credit, key: seq };
    if (current == null) {
      set({ current: moment });
      return 'shown';
    }
    set({ queue: [...queue, moment] });
    return 'queued';
  },
  dismiss: () => {
    const { queue } = get();
    if (queue.length > 0) {
      const [next, ...rest] = queue;
      set({ current: next, queue: rest });
    } else {
      set({ current: null });
    }
  },
}));
