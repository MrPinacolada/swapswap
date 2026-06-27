/** The reclaim window: a left-swiped item stays reclaimable for 72h (D-08). After that the
 * backend drops it from GET /swipes/missed, so this is just for the on-card countdown copy. */
const WINDOW_HOURS = 72;
/** Below this many hours left, the countdown switches from calm to a gentle nudge (no alarm). */
export const MISSED_URGENT_HOURS = 12;

/**
 * Hours left in the 72h reclaim window, computed from the UTC `swiped_left_at` ISO string.
 * Rounded UP so «Ещё 1 ч» shows for the final stretch instead of «0 ч» (hours, not minutes,
 * per the UX spec). Clamped to `[0, 72]`; an unparseable date yields the full window so the
 * row never reads as already-expired by accident.
 */
export function hoursLeftInWindow(swipedLeftAt: string, now: number = Date.now()): number {
  const swipedMs = Date.parse(swipedLeftAt);
  if (Number.isNaN(swipedMs)) return WINDOW_HOURS;
  const elapsedHours = (now - swipedMs) / 3_600_000;
  const left = WINDOW_HOURS - elapsedHours;
  if (left <= 0) return 0;
  if (left >= WINDOW_HOURS) return WINDOW_HOURS;
  return Math.ceil(left);
}

/** RU plural for the countdown chip: 1 час · 2 часа · 5 часов → «Ещё N ч» keeps it short. */
export function hoursLeftLabel(hours: number): string {
  return `Ещё ${hours} ч`;
}
