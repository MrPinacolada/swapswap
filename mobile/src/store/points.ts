import { create } from 'zustand';

import { getBalance } from '../api/points';

/** Points balance shown in the Profile (ЛК, not the feed). `available` is spendable; `held`
 * is frozen by a live deal (AGREED/GIVER_CONFIRMED). Pulled on demand. */
interface PointsState {
  available: number | null; // null = not loaded yet
  held: number;
  committed: number; // D-97: занято живыми заявками — цифра, которую вычитает request-гард
  /** Загрузка баланса упала и значения так и нет. Отделяет «ещё не знаю» от «не смог узнать»:
   * без этого флага профиль показывал вечно пульсирующий скелетон вместо числа, и владелец
   * читал это как «приложение грузится» (owner-фидбэк 2026-08-22). */
  failed: boolean;
  refresh: () => Promise<void>;
}

export const usePoints = create<PointsState>((set, get) => ({
  available: null,
  held: 0,
  committed: 0,
  failed: false,
  refresh: async () => {
    try {
      const b = await getBalance();
      set({ available: b.available, held: b.held, committed: b.committed ?? 0, failed: false });
    } catch {
      // Значение оставляем прежним: если баланс уже был показан, отказ рефетча — не новость.
      // А вот когда показывать нечего, экран обязан сказать это словами, а не пульсацией.
      if (get().available === null) set({ failed: true });
    }
  },
}));
