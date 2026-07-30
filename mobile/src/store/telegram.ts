import { create } from 'zustand';

import { getTelegramLinkStatus } from '../api/telegram';

/** D-55 PR-B2: состояние привязки Telegram-бота. linked=null — ещё не знаем (не показываем
 * нуджи, пока не убедились, что НЕ подключён — иначе мигают у уже подключённых). */
interface TelegramState {
  linked: boolean | null;
  /** Согласие писать в чат. linked && !notify → «Включить уведомления», а не «Подключить бота». */
  notify: boolean;
  refresh: () => Promise<void>;
  markLinked: (v: boolean) => void;
  markNotify: (v: boolean) => void;
}

export const useTelegram = create<TelegramState>((set) => ({
  linked: null,
  notify: false,
  refresh: async () => {
    try {
      const { linked, notifications_enabled } = await getTelegramLinkStatus();
      set({ linked, notify: notifications_enabled });
    } catch {
      /* сеть/401 — остаёмся в null, нуджи молчат */
    }
  },
  markLinked: (v) => set({ linked: v }),
  markNotify: (v) => set({ notify: v }),
}));
