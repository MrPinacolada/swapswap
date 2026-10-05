import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';

import {
  afterAsk,
  ASK_SESSION_GAP_MS,
  decideShopAsk,
  EMPTY_ASK,
  parseAskRecord,
  type AskKind,
  type AskRecord,
} from '../lib/shopPushAsk';
import { pushNativeAvailable } from '../lib/pushNative';
import { getPushPermission, type PushPermission } from '../lib/registerForPush';
import type { ShopProductCard } from '../types/shop';

/**
 * Состояние карточки-просьбы в колоде Shop. Правила — `lib/shopPushAsk.ts`, здесь только память:
 * лестница на диске, счёт сердечек сессии в памяти.
 *
 * Отдельный ключ, а не `push_primer_v2`: у праймера по моментам воронки Даром (первая вещь,
 * первая заявка) своя политика — не больше двух показов за жизнь, пауза 30 дней. Лестница Shop
 * живёт по другим правилам, и общий счётчик сжёг бы одну политику другой.
 */
const KEY = 'shop_push_ask_v1';

export interface AskPending {
  kind: AskKind;
  /** Вещь, на сердечке которой встала карточка: её фото на карточке (кадр 05). */
  product: ShopProductCard;
  /** Шаг лестницы и круг на момент показа — в аналитику. */
  step: number;
  cycle: number;
  /** Место в колоде: сколько карточек товаров лежит перед просьбой (как у разделителей). */
  index: number;
}

interface ShopPushAskState {
  record: AskRecord | null; // null — ещё не прочитали с диска
  /** Разрешение ОС, прочитанное заранее (`refreshPermission`). Решение принимается в момент
   *  свайпа, синхронно: тогда карточка ложится в колоду вместе со сменой верхней карточки, а не
   *  возникает поверх неё через миг (владелец 05.10). `null` — ещё не прочитали, молчим. */
  permission: PushPermission | null;
  supported: boolean;
  hearts: number;
  lastHeartAt: number;
  askedThisSession: boolean;
  pending: AskPending | null;
  hydrate: () => Promise<void>;
  refreshPermission: () => Promise<void>;
  /** Сердечко в ленте Shop. Возвращает номер сердечка в сессии. */
  noteHeart: (now: number) => number;
  /** Решить по этому сердечку; при «да» карточка ложится в колоду на место `index`. */
  consider: (product: ShopProductCard, hearts: number, index: number, now: number) => boolean;
  /** Колода сдвинулась (карточка уехала из списка) — место просьбы сдвигается следом. */
  shiftIndex: (removedAt: number) => void;
  /** Карточка ушла с экрана (свайп или кнопка). Возвращает то, что на ней было. Исход пишется
   *  отдельно, `settle`: системный диалог отвечает позже, а колода не должна его ждать. */
  close: () => AskPending | null;
  /** Исход показа: `granted` — разрешение выдано; иначе лестница делает шаг. */
  settle: (granted: boolean, now: number) => void;
  /** Колода сменилась: место просьбы больше ничего не значит (tester 05.10, M-2). */
  drop: () => void;
}

export const useShopPushAsk = create<ShopPushAskState>((set, get) => ({
  record: null,
  permission: null,
  supported: false,
  hearts: 0,
  lastHeartAt: 0,
  askedThisSession: false,
  pending: null,

  hydrate: async () => {
    if (get().record) return;
    let raw: string | null = null;
    try {
      raw = await SecureStore.getItemAsync(KEY);
    } catch {
      raw = null;
    }
    set({ record: parseAskRecord(raw) });
  },

  refreshPermission: async () => {
    try {
      const supported = pushNativeAvailable;
      const permission = supported ? await getPushPermission() : 'undetermined';
      set({ permission, supported });
    } catch {
      // не прочитали — остаётся прошлое значение; при `null` карточка просто не встанет
    }
  },

  noteHeart: (now) => {
    const s = get();
    // Долгая тишина — новая сессия: счёт сердечек и «уже спрашивали» начинаются заново.
    const fresh = s.lastHeartAt === 0 || now - s.lastHeartAt > ASK_SESSION_GAP_MS;
    const hearts = fresh ? 1 : s.hearts + 1;
    set({
      hearts,
      lastHeartAt: now,
      askedThisSession: fresh ? false : s.askedThisSession,
      // Новая сессия — несыгранная просьба прошлой со старым местом в колоде не нужна.
      pending: fresh ? null : s.pending,
    });
    return hearts;
  },

  consider: (product, hearts, index, now) => {
    const s = get();
    // Диск или разрешение ещё не прочитаны — молчим: показать «на всякий случай» значит сдвинуть
    // чужую лестницу или спросить у того, кто уже разрешил.
    if (!s.record || s.permission == null || s.pending) return false;
    const kind = decideShopAsk({
      record: s.record,
      hearts,
      askedThisSession: s.askedThisSession,
      permission: s.permission,
      supported: s.supported,
      now,
    });
    if (!kind) return false;
    set({
      pending: { kind, product, step: s.record.step, cycle: s.record.cycle, index },
      askedThisSession: true,
    });
    return true;
  },

  shiftIndex: (removedAt) => {
    const p = get().pending;
    if (p && p.index > removedAt) set({ pending: { ...p, index: p.index - 1 } });
  },

  drop: () => set({ pending: null }),

  close: () => {
    const shown = get().pending;
    set({ pending: null });
    return shown;
  },

  settle: (granted, now) => {
    const record = afterAsk(get().record ?? EMPTY_ASK, granted, now);
    set({ record });
    void SecureStore.setItemAsync(KEY, JSON.stringify(record)).catch(() => undefined);
  },
}));
