import { create } from 'zustand';

import { getShopLookCard } from '../api/shop';
import { duelIndex } from '../lib/shopDuel';
import { canLookToday, noteInsertShown } from '../lib/shopInsertQuota';
import { track } from '../lib/telemetry';
import { WARDROBE_ENABLED } from '../lib/wardrobe';
import type { ShopLookCard } from '../types/shopApi';

/** Карточка образа не раньше этой по счёту карточки сессии (холст, правила карточки образа). */
export const LOOK_AFTER_CARDS = 8;
/** Тишина в ленте дольше этого — новая сессия: карточка образа снова может встать. */
const SESSION_GAP_MS = 30 * 60 * 1000;

type Dir = 'take' | 'skip';

export interface LookSlotState {
  card: ShopLookCard;
  index: number;
  key: string;
  leave: Dir | null;
  /** Ушла кнопкой «Примерить в гардеробе», а не свайпом. */
  tried: boolean;
}

/**
 * Карточка образа в колоде Shop (владелец 04–05.10, холст кадры 12–13). Образ собирает сервер
 * (`GET /shop/look-card`); здесь — когда её поставить и что с ней сейчас.
 *
 * Одна за сессию, не раньше 8-й карточки, не ближе пяти товаров к другим вставкам (`duelIndex`).
 * Тап по пушу «Собрали образ» (`requestNow`) снимает порог восьми карточек: человек пришёл за
 * образом, ждать восьмой карточки незачем.
 */
interface ShopLookState {
  swipes: number;
  lastSwipeAt: number;
  shownThisSession: boolean;
  loading: boolean;
  now: boolean;
  /** Поколение колоды: ответ, доехавший после перечитки колоды, не ставится (tester 05.10). */
  gen: number;
  slot: LookSlotState | null;
  /** Любой свайп товара в ленте Shop. */
  noteSwipe: (ctx: {
    swipedAt: () => number;
    lastInsert: () => number | null;
    placed: (at: number) => void;
    /** Потолок вставок за сессию ещё не выбран (`lib/shopInsertQuota`). */
    canPlace: () => boolean;
  }) => void;
  /** Пуш «Собрали образ»: поставить карточку на ближайшем свайпе. */
  requestNow: () => void;
  leave: (dir: Dir) => void;
  /** «Примерить в гардеробе» сработало: карточка уходит сама. */
  tried: () => void;
  /** Карточка ушла из колоды. */
  gone: () => void;
  shiftIndex: (removedAt: number) => void;
  /** Колода сменилась: место карточки больше ничего не значит (tester 05.10, M-2). Несыгранная
   *  карточка может встать снова в этой же сессии. */
  drop: () => void;
}

function counts(card: ShopLookCard) {
  return {
    own_items: card.members.filter((m) => m.kind === 'own').length,
    saved_items: card.members.filter((m) => m.kind === 'saved').length,
    shop_items: card.members.filter((m) => m.kind === 'shop').length,
  };
}

export const useShopLook = create<ShopLookState>((set, get) => ({
  swipes: 0,
  lastSwipeAt: 0,
  shownThisSession: false,
  loading: false,
  now: false,
  gen: 0,
  slot: null,

  noteSwipe: (ctx) => {
    if (!WARDROBE_ENABLED) return; // без гардероба примерять негде — карточки нет
    const t = Date.now();
    const s = get();
    const fresh = s.lastSwipeAt === 0 || t - s.lastSwipeAt > SESSION_GAP_MS;
    const swipes = fresh ? 1 : s.swipes + 1;
    set({
      swipes,
      lastSwipeAt: t,
      shownThisSession: fresh ? false : s.shownThisSession,
      slot: fresh ? null : s.slot,
    });
    const st = get();
    if (st.loading || st.slot || st.shownThisSession) return;
    if (!st.now && swipes < LOOK_AFTER_CARDS) return;
    // Образ не чаще раза в день; по пушу «Собрали образ» — всегда: человек пришёл за ним.
    if (!st.now && (!canLookToday() || !ctx.canPlace())) return;
    set({ loading: true });
    const gen = get().gen;
    getShopLookCard()
      .then((card) => {
        // Образа нет (или нет гардероба) — в этой сессии больше не спрашиваем (tester 05.10, M-1):
        // иначе запрос с подборщиком уходил бы на каждом свайпе после восьмого.
        if (!card) {
          set({ shownThisSession: true, now: false });
          return;
        }
        if (get().slot || get().gen !== gen) return;
        noteInsertShown('look');
        const index = duelIndex(ctx.swipedAt(), ctx.lastInsert());
        ctx.placed(index);
        track('client:shop_look_card_shown', counts(card));
        set({
          shownThisSession: true,
          now: false,
          slot: { card, index, key: `look-${card.signature}`, leave: null, tried: false },
        });
      })
      .catch(() => set({ shownThisSession: true, now: false }))
      .finally(() => set({ loading: false }));
  },

  requestNow: () => set({ now: true, shownThisSession: false }),

  leave: (dir) => {
    const slot = get().slot;
    if (slot) set({ slot: { ...slot, leave: dir } });
  },

  tried: () => {
    const slot = get().slot;
    if (slot) set({ slot: { ...slot, leave: 'take', tried: true } });
  },

  gone: () => {
    const slot = get().slot;
    if (!slot) return;
    if (!slot.tried) track('client:shop_look_card_skip', {});
    set({ slot: null });
  },

  drop: () => {
    set({ gen: get().gen + 1 });
    if (get().slot) set({ slot: null, shownThisSession: false });
  },

  shiftIndex: (removedAt) => {
    const slot = get().slot;
    if (slot && slot.index > removedAt) set({ slot: { ...slot, index: slot.index - 1 } });
  },
}));
