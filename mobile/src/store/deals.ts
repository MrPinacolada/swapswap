import { create } from 'zustand';

import type { FavSegment } from '../navigation/types';
import type { DealRequest, IncomingRequest } from '../types/deal';

/** Giver-side queue of incoming «Хочу забрать» requests (deal:requested WS event + /deals/incoming).
 * Drives the «N» badge on «Сделки» and is the source the accept-card reads when the giver taps a
 * «Хотят забрать» row. Presentation is imperative (the row tap calls AcceptCard.open) — NOT driven
 * from here — because `present()` fired outside a gesture frame is dropped on this stack (B-18). */
interface DealsState {
  pending: DealRequest[];
  /** Add ONE incoming request (live deal:requested WS event) → bumps the badge. */
  onRequested: (r: IncomingRequest) => void;
  /** Replace the queue with the server's current set (GET /deals/incoming). Drops requests no longer
   * pending server-side (accepted/declined/deleted). Reuses existing objects (stable refs). */
  reconcile: (reqs: IncomingRequest[]) => void;
  /** Remove one request (after accept/decline, or when it's gone server-side). */
  dismiss: (dealId: number) => void;
  /** B-35: which «Избранное» segment is selected. Held here (not local screen state) so the
   * incoming-request toast can jump straight to «Сделки» from a tap handler — no setState-in-effect,
   * no nav params. FavoritesScreen reads it; the Segmented control + the toast both write it. */
  favTab: FavSegment;
  setFavTab: (t: FavSegment) => void;
  /** Бамп-сигнал «список сделок устарел» (зеркало useFavoritesSignal). deal:requested /
   * deal:accepted / deal:declined не проходят через чат-бридж, поэтому список обновлялся
   * только перезагрузкой (баги: «чип есть — список пуст», «выбрали, а строка не стала
   * „Договорились“»). FavoritesScreen подписан → loadDeals(). */
  listRefreshAt: number;
  bumpList: () => void;
  /** D-110: непрочитанные сообщения по сделкам, {dealId: сколько}. Живёт здесь, а не в экране,
   * потому что точку на табе видно с ЛЮБОГО экрана, а `/deals` тянет только «Избранное».
   * Схема ровно как у `pending`: WS бампает живьём, серверный список сверяет.
   *
   * Ноль как отсутствие ключа не хранится — иначе словарь растёт мусором на каждой сделке. */
  unread: Record<number, number>;
  /** Сверка с сервером (GET /deals) — заменяет карту целиком, роняя всё, чего сервер не считает
   * непрочитанным. Иначе счётчик, погашенный со второго устройства, здесь бы завис. */
  reconcileUnread: (rows: { id: number; unread_count: number }[]) => void;
  /** Живое входящее по WS. Экран сделок в этот момент может быть не смонтирован. */
  bumpUnread: (dealId: number) => void;
  /** Чат открыт/прочитан — гасим локально, не дожидаясь следующего GET /deals. */
  clearUnread: (dealId: number) => void;
}

let seq = 0;

export const useDeals = create<DealsState>((set) => ({
  pending: [],
  onRequested: (r) =>
    set((s) => {
      if (s.pending.some((p) => p.deal_id === r.deal_id)) return s; // already queued
      seq += 1;
      return { pending: [...s.pending, { ...r, key: seq }] };
    }),
  reconcile: (reqs) =>
    set((s) => {
      const byId = new Map(s.pending.map((p) => [p.deal_id, p]));
      let changed = reqs.length !== s.pending.length;
      const pending = reqs.map((r) => {
        const existing = byId.get(r.deal_id);
        if (existing) return existing; // reuse the SAME object → stable ref
        changed = true;
        seq += 1;
        return { ...r, key: seq };
      });
      return changed ? { pending } : s;
    }),
  dismiss: (dealId) => set((s) => ({ pending: s.pending.filter((p) => p.deal_id !== dealId) })),
  unread: {},
  reconcileUnread: (rows) =>
    set((s) => {
      const next: Record<number, number> = {};
      for (const r of rows) if (r.unread_count > 0) next[r.id] = r.unread_count;
      const same =
        Object.keys(next).length === Object.keys(s.unread).length &&
        Object.entries(next).every(([k, v]) => s.unread[Number(k)] === v);
      return same ? s : { unread: next }; // стабильная ссылка — иначе таб перерисовывается на каждом рефетче
    }),
  bumpUnread: (dealId) =>
    set((s) => ({ unread: { ...s.unread, [dealId]: (s.unread[dealId] ?? 0) + 1 } })),
  clearUnread: (dealId) =>
    set((s) => {
      if (!(dealId in s.unread)) return s;
      const { [dealId]: _gone, ...rest } = s.unread;
      return { unread: rest };
    }),
  favTab: 'saved',
  setFavTab: (t) => set({ favTab: t }),
  listRefreshAt: 0,
  bumpList: () => set((s) => ({ listRefreshAt: s.listRefreshAt + 1 })),
}));
