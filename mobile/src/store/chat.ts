import { create } from 'zustand';

import type { ChatMessage, DealStatus } from '../types/deal';

/** WS → screen bridge for the deal chat. `useRealtime` pushes incoming events here; an open
 * DealChatScreen (and the My Deals list) react via the bumped `seq`. Kept out of the screen's
 * local state so a message that arrives while the screen is unmounted is simply re-fetched on
 * next open (REST is the source of truth). `seq` makes repeated same-payload events re-fire. */
interface ChatBridge {
  message: { dealId: number; msg: ChatMessage; seq: number } | null;
  status: { dealId: number; status: DealStatus; seq: number } | null;
  reminder: { dealId: number; text: string; seq: number } | null;
  /** D-174: собеседник прочитал чат до сообщения `upTo` (WS `deal:read`) — галки становятся двойными. */
  read: { dealId: number; upTo: number; seq: number } | null;
  /** D-110: сделка, чат которой сейчас на экране и в фокусе. Нужна, чтобы НЕ показывать тост и
   * НЕ зажигать счётчик по сообщению, которое человек прямо сейчас видит живьём. Ставится
   * `useFocusEffect` в DealChatScreen, снимается при уходе. */
  activeDealId: number | null;
  setActiveDeal: (dealId: number | null) => void;
  pushMessage: (dealId: number, msg: ChatMessage) => void;
  pushStatus: (dealId: number, status: DealStatus) => void;
  pushReminder: (dealId: number, text: string) => void;
  pushRead: (dealId: number, upTo: number) => void;
}

let seq = 0;

export const useChatBridge = create<ChatBridge>((set) => ({
  message: null,
  status: null,
  reminder: null,
  read: null,
  activeDealId: null,
  setActiveDeal: (dealId) => set({ activeDealId: dealId }),
  pushMessage: (dealId, msg) => {
    seq += 1;
    set({ message: { dealId, msg, seq } });
  },
  pushStatus: (dealId, status) => {
    seq += 1;
    set({ status: { dealId, status, seq } });
  },
  pushReminder: (dealId, text) => {
    seq += 1;
    set({ reminder: { dealId, text, seq } });
  },
  pushRead: (dealId, upTo) => {
    seq += 1;
    set({ read: { dealId, upTo, seq } });
  },
}));
