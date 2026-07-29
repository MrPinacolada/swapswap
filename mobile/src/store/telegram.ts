import { create } from 'zustand';

import { getTelegramLinkStatus } from '../api/telegram';

/** D-55 PR-B2: состояние привязки Telegram-бота. linked=null — ещё не знаем (не показываем
 * нуджи, пока не убедились, что НЕ подключён — иначе мигают у уже подключённых). */
interface TelegramState {
  linked: boolean | null;
  refresh: () => Promise<void>;
  markLinked: (v: boolean) => void;
}

export const useTelegram = create<TelegramState>((set) => ({
  linked: null,
  refresh: async () => {
    try {
      const { linked } = await getTelegramLinkStatus();
      set({ linked });
    } catch {
      /* сеть/401 — остаёмся в null, нуджи молчат */
    }
  },
  markLinked: (v) => set({ linked: v }),
}));
