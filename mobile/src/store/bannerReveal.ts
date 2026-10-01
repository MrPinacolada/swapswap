import { AppState } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { create } from 'zustand';

import {
  advance,
  bannerRank,
  initialClock,
  nextCheckMs,
  noteBackground,
  noteForeground,
  noteSwipe,
  noteTouch,
  type RevealBanner,
  type RevealClock,
  type RevealStage,
  setCounting,
} from '../lib/bannerReveal';
import { track } from '../lib/telemetry';

/**
 * Стор въезда плашек над лентой (D-172). Правила и почему они такие — `lib/bannerReveal.ts`;
 * здесь только часы между вызовами, таймер пробуждения и событие показа.
 *
 * Подписчиков два вида. Ленты (Shop и Даром) сообщают, идут ли у них часы (`bannerFeedFocus`), о
 * свайпе (`bannerSwipe`) и о пальце на карточке (`bannerTouch`). Плашки сообщают, есть ли им что
 * сказать (`setBannerEligible`), и спрашивают, пора ли им быть на экране (`useBannerShown`).
 */
interface RevealState {
  stage: RevealStage;
  eligible: Record<RevealBanner, boolean>;
}

const useRevealStore = create<RevealState>(() => ({
  stage: 0,
  eligible: { push: false, update: false },
}));

let clock: RevealClock = initialClock();
let timer: ReturnType<typeof setTimeout> | null = null;
/** Идут ли часы у каждой ленты: лента в фокусе, приложение активно, поверх ничего не открыто. */
const feedCounting = new Map<string, boolean>();
/** Куда ведёт плашка уведомлений — только для события показа. */
let pushAction: string | null = null;

function eligibleCount(): number {
  const { eligible } = useRevealStore.getState();
  return (eligible.push ? 1 : 0) + (eligible.update ? 1 : 0);
}

function anyCounting(): boolean {
  for (const v of feedCounting.values()) if (v) return true;
  return false;
}

/** Знаменатель к тапам `push_banner` / `update_banner`: без него долю тапов не посчитать. */
function reportShown(stage: RevealStage): void {
  const { eligible } = useRevealStore.getState();
  const banner = (['push', 'update'] as const).find((b) => bannerRank(b, eligible) === stage);
  if (!banner) return;
  track('client:banner_shown', {
    banner,
    ...(banner === 'push' && pushAction ? { action: pushAction } : {}),
  });
}

function commit(next: RevealClock): void {
  const prev = clock.stage;
  clock = next;
  if (next.stage !== useRevealStore.getState().stage) {
    useRevealStore.setState({ stage: next.stage });
    if (next.stage > prev) reportShown(next.stage);
  }
  schedule();
}

function schedule(): void {
  if (timer) {
    clearTimeout(timer);
    timer = null;
  }
  const ms = nextCheckMs(clock, Date.now(), eligibleCount());
  if (ms == null) return;
  timer = setTimeout(() => {
    timer = null;
    commit(advance(clock, Date.now(), eligibleCount()));
  }, ms);
}

function step(next: RevealClock): void {
  commit(advance(next, Date.now(), eligibleCount()));
}

/** Лента сообщает, идут ли у неё часы. `source` — какая лента: часы общие, источники разные. */
export function bannerFeedFocus(source: string, counting: boolean): void {
  feedCounting.set(source, counting);
  step(setCounting(clock, anyCounting(), Date.now()));
}

export function bannerSwipe(): void {
  step(noteSwipe(clock, Date.now()));
}

/** Палец лёг на карточку колоды или ушёл с неё (кнопки ✕/♥ — тоже «ушёл»: дальше выброс). */
export function bannerTouch(down: boolean): void {
  step(noteTouch(clock, down, Date.now()));
}

export function setBannerEligible(
  banner: RevealBanner,
  eligible: boolean,
  action?: string | null,
): void {
  if (banner === 'push') pushAction = action ?? null;
  const cur = useRevealStore.getState().eligible;
  if (cur[banner] !== eligible) {
    useRevealStore.setState({ eligible: { ...cur, [banner]: eligible } });
  }
  step(clock);
}

/** Пора ли плашке быть на экране. Без анимаций (reduced motion) задержки нет: она нужна только
 *  ради въезда, а без движения лишь дёрнула бы карточку на десятой секунде (impeccable). */
export function useBannerShown(banner: RevealBanner): boolean {
  const reduceMotion = useReducedMotion();
  return useRevealStore((s) => {
    const rank = bannerRank(banner, s.eligible);
    return rank > 0 && (reduceMotion || s.stage >= rank);
  });
}

// Фон и возврат: после 30 минут в фоне — новая сессия, плашки снова ждут отсчёта.
AppState.addEventListener('change', (next) => {
  if (next === 'active') {
    const fresh = noteForeground(clock, Date.now());
    step(setCounting(fresh, anyCounting(), Date.now()));
  } else if (next === 'background') {
    step(noteBackground(clock, Date.now()));
  }
});
