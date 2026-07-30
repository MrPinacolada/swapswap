import { create } from 'zustand';

import { fetchBalances } from '../lib/payments';

/**
 * Балансы примерок (D-55): два НЕЗАВИСИМЫХ кошелька, читаются из одной лёгкой ручки
 * `/billing/balance` (два числа, без цен — поэтому она разрешена и в iOS-сборке).
 *
 * Зачем стор, а не запрос на открытии шторки (owner 2026-07-30): при асинхронном запросе первый
 * кадр рисовался по старому состоянию и через полсекунды прыгал на кассу — «моргание стейта».
 * Здесь баланс известен ЗАРАНЕЕ: грузим на входе в ленту и обновляем на возврате в приложение,
 * а шторка открывается уже с готовым числом.
 *
 * `tryon === null` — «ещё не знаем»: это НЕ ноль. Различать обязательно, иначе на первом запуске
 * человек увидит кассу до того, как мы вообще спросили сервер.
 */
interface CreditsState {
  tryon: number | null;
  look: number | null;
  refresh: () => Promise<void>;
  /** Локальный декремент после успешной примерки — без похода на сервер. */
  spend: (wallet: 'tryon' | 'look') => void;
  /** Явная установка (ответ примерки несёт актуальный остаток; WS-событие о зачислении). */
  set: (wallet: 'tryon' | 'look', value: number) => void;
}

export const useCredits = create<CreditsState>((set) => ({
  tryon: null,
  look: null,
  refresh: async () => {
    const b = await fetchBalances();
    if (b) set({ tryon: b.balance, look: b.look_balance });
    // Ошибка сети — оставляем прошлое значение: показать «ещё не знаем» лучше, чем соврать нулём.
  },
  spend: (wallet) =>
    set((s) => {
      const cur = wallet === 'look' ? s.look : s.tryon;
      if (cur == null) return s;
      return wallet === 'look' ? { look: Math.max(0, cur - 1) } : { tryon: Math.max(0, cur - 1) };
    }),
  set: (wallet, value) => set(wallet === 'look' ? { look: value } : { tryon: value }),
}));
