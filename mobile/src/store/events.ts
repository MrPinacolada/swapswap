import { create } from 'zustand';

import { getActiveEvents } from '../api/events';
import type { EventCard } from '../types/event';

/**
 * Event announcements (D-49). Deliberately NOT the signature-moment store — an admin broadcast must
 * never reuse the two funnel peaks' celebration grammar (ux-gate: it would cheapen «тебя выбрали» /
 * «вещь дома», see haptics.ts #30). This holds the active list (for the Feed banner) + a small FIFO
 * queue for the first-time full-screen overlay.
 *
 * Seen-state is SERVER-side (EventSeen): `EventCard.seen` is the durable truth across reinstalls and
 * devices — better than the AsyncStorage the ux gate assumed. `presentedThisSession` only bridges
 * the gap between showing the overlay and the POST /seen landing in the next /active fetch, so a
 * refetch mid-session can't re-present the same event.
 */

const MAX_QUEUE = 3;

// Non-reactive: which events already took the full-screen this app run (drives no render).
const presentedThisSession = new Set<number>();

interface EventsState {
  active: EventCard[]; // nearest first; banner shows active[0]
  current: EventCard | null; // overlay on screen
  queue: EventCard[]; // overlays waiting behind current
  /** Идёт запрос, который МОЖЕТ поднять оверлей (то есть `refresh(true)`). Нужен не этому экрану,
   *  а соседям по полноэкранному месту: анонс образа дня (D-125) принимает решение на монтировании
   *  ленты — ровно тогда, когда этот запрос ещё в полёте. Без флага он видит пустое место,
   *  показывается, тратит свою единственную за жизнь отметку, и через долю секунды оверлей события
   *  ложится сверху. Читается через `store/fullScreen.ts`. */
  overlayPending: boolean;
  /** Refetch /active. `enqueueOverlay` (Feed focus/foreground only) also queues unseen events for
   * the first-time overlay; WS nudges pass false so a background push never pops a takeover. */
  refresh: (enqueueOverlay?: boolean) => Promise<void>;
  dismissOverlay: () => void;
  /** Drop an event (WS event:cancelled / event:ended) from banner + overlay without a poll. */
  removeEvent: (id: number) => void;
}

// Сколько запросов «с постановкой в очередь оверлея» сейчас в полёте. Модульный счётчик, а не поле
// стора: соседям нужен готовый ответ «занято ли», а не арифметика.
let overlayInFlight = 0;

export const useEvents = create<EventsState>((set, get) => ({
  active: [],
  current: null,
  queue: [],
  overlayPending: false,
  refresh: async (enqueueOverlay = false) => {
    // Флаг поднимаем ДО await'а и снимаем в finally — после того, как `current`/`queue` уже
    // проставлены. Момента, когда «запроса нет и оверлея ещё нет», для соседей не существует.
    //
    // Считаем запросы, а не держим булев флаг: `refresh(true)` не защищён от переоткрытия, а
    // поводов два — монтирование ленты и КАЖДОЕ возвращение в `active`. iOS отдаёт
    // `inactive → active` на одной только шторке уведомлений, так что два запроса внахлёст —
    // обычное дело. С булевым флагом `finally` первого снимал занятость, пока второй ещё в полёте:
    // сосед видел свободное место, показывался, а через долю секунды сверху ложился анонс
    // офлайн-свопа из второго ответа. Ровно та гонка, ради которой флаг и заводился.
    if (enqueueOverlay) set({ overlayPending: ++overlayInFlight > 0 });
    try {
      let cards: EventCard[];
      try {
        cards = await getActiveEvents();
      } catch {
        return; // transient network error → keep the last good state
      }
      set({ active: cards });
      if (!enqueueOverlay) return;
      const { current, queue } = get();
      const shown = new Set(
        [current?.id, ...queue.map((e) => e.id)].filter((x): x is number => x != null),
      );
      const fresh = cards
        .filter((c) => !c.seen && !presentedThisSession.has(c.id) && !shown.has(c.id))
        .slice(0, MAX_QUEUE);
      if (fresh.length === 0) return;
      fresh.forEach((c) => presentedThisSession.add(c.id));
      if (current == null) {
        set({ current: fresh[0] ?? null, queue: [...queue, ...fresh.slice(1)] });
      } else {
        set({ queue: [...queue, ...fresh] });
      }
    } finally {
      if (enqueueOverlay) set({ overlayPending: --overlayInFlight > 0 });
    }
  },
  dismissOverlay: () => {
    const { queue } = get();
    if (queue.length > 0) {
      const [next, ...rest] = queue;
      set({ current: next, queue: rest });
    } else {
      set({ current: null });
    }
  },
  removeEvent: (id) => {
    const { active, current, queue } = get();
    const nextActive = active.filter((e) => e.id !== id);
    if (current?.id === id) {
      const [next, ...rest] = queue;
      set({ active: nextActive, current: next ?? null, queue: rest });
    } else {
      set({ active: nextActive, queue: queue.filter((e) => e.id !== id) });
    }
  },
}));
