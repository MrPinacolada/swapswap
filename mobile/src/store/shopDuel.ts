import { create } from 'zustand';

import { getShopDuel, unfavoriteProduct } from '../api/shop';
import { DUEL_FRESH_MAX, duelIndex, wantsDuel } from '../lib/shopDuel';
import { canDuelToday, noteInsertShown } from '../lib/shopInsertQuota';
import { track } from '../lib/telemetry';
import type { ShopProductCard } from '../types/shop';
import { useShop } from './shop';
import type { ShopDuel } from '../types/shopApi';

export type DuelSide = 'left' | 'right';
type Dir = 'take' | 'skip';

/** Карточка-дуэль в колоде: пара, место, что на ней сейчас и не уводит ли её кнопка. */
export interface DuelSlot {
  duel: ShopDuel;
  /** Место в колоде: сколько товаров перед ней (как у разделителей поиска). */
  index: number;
  key: string;
  phase: 'pair' | 'result' | 'both';
  chosen: DuelSide | null;
  leave: Dir | null;
}

/**
 * Состояние карточки-дуэли в колоде Shop (05.10). Правила — `lib/shopDuel.ts`, пару подбирает
 * сервер (`GET /shop/duel`). Здесь счёт сессии и сама карточка, пока она в колоде.
 *
 * Сессия та же, что у просьбы об уведомлениях (`store/shopPushAsk`): первое сердечко после долгой
 * тишины (`hearts === 1`) начинает всё заново.
 */
interface ShopDuelState {
  shown: number;
  skipsInRow: number;
  /** Товары, сохранённые в этой сессии, новые первыми. */
  fresh: number[];
  loading: boolean;
  /** Номер сессии: ответ сервера, доехавший в следующую сессию, не ставится. */
  session: number;
  slot: DuelSlot | null;
  /** Сердечко в ленте. `swipedAt` — место сохранённого товара в колоде, `lastInsert` — место
   *  последней вставки (просьбы) для отступа между вставками. */
  noteHeart: (
    product: ShopProductCard,
    hearts: number,
    asked: boolean,
    ctx: {
      swipedAt: () => number;
      lastInsert: () => number | null;
      placed: (at: number) => void;
      /** Потолок вставок за сессию ещё не выбран (`lib/shopInsertQuota`). */
      canPlace: () => boolean;
    },
  ) => void;
  pick: (side: DuelSide, via: 'photo' | 'label') => void;
  both: () => void;
  /** «Передумала» на итоге: назад к паре. */
  undo: () => void;
  /** Увести карточку кнопкой (скринридер «Пропустить»). */
  leave: (dir: Dir) => void;
  /** Карточка ушла из колоды. Возвращает фазу, в которой ушла. */
  gone: (dir: Dir) => DuelSlot['phase'] | null;
  /** Товар уехал из колоды — место дуэли сдвигается следом. */
  shiftIndex: (removedAt: number) => void;
  /** Колода сменилась: место дуэли больше ничего не значит (tester 05.10, M-2). */
  drop: () => void;
}

export const useShopDuel = create<ShopDuelState>((set, get) => ({
  shown: 0,
  skipsInRow: 0,
  fresh: [],
  loading: false,
  session: 0,
  slot: null,

  noteHeart: (product, hearts, asked, ctx) => {
    if (hearts === 1) {
      set({ shown: 0, skipsInRow: 0, fresh: [], session: get().session + 1, slot: null });
    }
    const fresh = [product.id, ...get().fresh.filter((id) => id !== product.id)].slice(
      0,
      DUEL_FRESH_MAX,
    );
    set({ fresh });
    const s = get();
    // На сердечке, где легла просьба, дуэль не ищем: две вставки подряд — это уже не лента.
    if (asked || s.loading || s.slot) return;
    if (!wantsDuel({ shown: s.shown, skipsInRow: s.skipsInRow }, hearts)) return;
    if (!canDuelToday() || !ctx.canPlace()) return;
    set({ loading: true });
    const session = s.session;
    getShopDuel(fresh)
      .then((duel) => {
        const now = get();
        if (!duel || now.session !== session || now.slot) return;
        if (!canDuelToday() || !ctx.canPlace()) return;
        const index = duelIndex(ctx.swipedAt(), ctx.lastInsert());
        ctx.placed(index);
        noteInsertShown('duel');
        const shown = now.shown + 1;
        track('client:shop_duel_shown', { slot: shown });
        set({
          shown,
          slot: {
            duel,
            index,
            key: `duel-${duel.left.id}-${duel.right.id}`,
            phase: 'pair',
            chosen: null,
            leave: null,
          },
        });
      })
      .catch(() => undefined)
      .finally(() => set({ loading: false }));
  },

  pick: (side, via) => {
    const slot = get().slot;
    if (!slot || slot.phase !== 'pair') return;
    const mine = side === 'left' ? slot.duel.left : slot.duel.right;
    const other = side === 'left' ? slot.duel.right : slot.duel.left;
    track('client:shop_duel_pick', { side, cheaper: mine.price < other.price, via });
    set({ skipsInRow: 0, slot: { ...slot, phase: 'result', chosen: side } });
  },

  both: () => {
    const slot = get().slot;
    if (!slot || slot.phase !== 'pair') return;
    track('client:shop_duel_both', {});
    set({ skipsInRow: 0, slot: { ...slot, phase: 'both', leave: 'take' } });
  },

  undo: () => {
    const slot = get().slot;
    if (!slot || slot.phase !== 'result') return;
    track('client:shop_duel_undo', {});
    set({ slot: { ...slot, phase: 'pair', chosen: null } });
  },

  leave: (dir) => {
    const slot = get().slot;
    if (slot) set({ slot: { ...slot, leave: dir } });
  },

  gone: (dir) => {
    const slot = get().slot;
    if (!slot) return null;
    const side = dir === 'take' ? 'right' : 'left';
    if (slot.phase === 'pair') {
      track('client:shop_duel_skip', { dir: side });
      set({ skipsInRow: get().skipsInRow + 1 });
    } else if (slot.phase === 'result') {
      track('client:shop_duel_next', { dir: side });
      // Проигравшая уходит из сохранённых (владелец 05.10) — когда с итога ушли, а не в момент
      // выбора: «Передумала» тогда возвращает пару без повторного сохранения, и цена, от которой
      // считается «подешевела», у вещи не сбрасывается. Best-effort: не удалось — вещь остаётся.
      const loser = slot.chosen === 'left' ? slot.duel.right : slot.duel.left;
      unfavoriteProduct(loser.id)
        .then((count) => useShop.getState().dispatchUnseen({ type: 'server', count }))
        .catch(() => undefined);
    }
    set({ slot: null });
    return slot.phase;
  },

  drop: () => set({ slot: null, session: get().session + 1 }),

  shiftIndex: (removedAt) => {
    const slot = get().slot;
    if (slot && slot.index > removedAt) set({ slot: { ...slot, index: slot.index - 1 } });
  },
}));
