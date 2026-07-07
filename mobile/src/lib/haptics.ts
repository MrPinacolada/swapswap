import * as Haptics from 'expo-haptics';
import { Platform } from 'react-native';

/**
 * A single haptic *grammar* for the app — five verbs, each mapped to one physical
 * sensation, so touch feels intentional instead of «всё подряд вибрирует».
 *
 * The rule that makes it read as designed rather than noisy: escalation is earned.
 * A routine action ticks; a decision lands with weight; only the two emotional peaks
 * of the whole flow get `moment`. Scatter `moment` onto every notification and it
 * stops meaning anything — its scarcity is the feature (see #30: the celebration used
 * to fire on the routine «кто-то хочет твою вещь» while «тебя выбрали» was silent).
 *
 *   tick   — lightest. A selection/detent: checkbox, photo-step, crossing the swipe
 *            threshold. Frictionless, repeatable, never fatiguing.
 *   commit — a decision *lands* with body: swipe committed, primary confirm. Heavier
 *            than tick on purpose — you feel that you chose.
 *   arrive — something ambient arrived (заявка на твою вещь, вещь снова доступна).
 *            Present but soft — clearly *not* the peak, so the peak stays special.
 *   moment — RESERVED for the dopamine peaks: «тебя выбрали», «вещь дома». Use
 *            sparingly; two, maybe three call-sites in the entire app.
 *   oops   — a gentle reversal / recoverable «не вышло»: undo, a mild error. Signals
 *            «мы это откатили» without alarming.
 *
 * All calls are fire-and-forget and safe on any platform (no-op on web, swallow the
 * rejection expo-haptics throws on an unsupported device — never crash a gesture).
 */

const supported = Platform.OS === 'ios' || Platform.OS === 'android';

function fire(run: () => Promise<void>): void {
  if (!supported) return;
  run().catch(() => undefined);
}

export const haptics = {
  tick: (): void => fire(() => Haptics.selectionAsync()),
  commit: (): void => fire(() => Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium)),
  arrive: (): void => fire(() => Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light)),
  moment: (): void => fire(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success)),
  oops: (): void => fire(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning)),
};
