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
  pushMessage: (dealId: number, msg: ChatMessage) => void;
  pushStatus: (dealId: number, status: DealStatus) => void;
  pushReminder: (dealId: number, text: string) => void;
}

let seq = 0;

export const useChatBridge = create<ChatBridge>((set) => ({
  message: null,
  status: null,
  reminder: null,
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
}));
