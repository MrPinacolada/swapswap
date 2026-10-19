import { create } from 'zustand';

/**
 * Метки вкладок 2.0. Пока одна: «1» на «Шкафе» после «Нравится» на образе входа (7а,
 * `08-wave1-spec.md` §4): мини-копия кадра улетает в Шкаф, метка говорит, куда. Гаснет, когда
 * человек открыл Шкаф. Только в памяти: после перезапуска метка уже ни о чём не напоминает.
 */
interface Tab2State {
  wardrobeBadge: number;
  bumpWardrobe: () => void;
  clearWardrobe: () => void;
}

export const useTab2 = create<Tab2State>((set) => ({
  wardrobeBadge: 0,
  bumpWardrobe: () => set((s) => ({ wardrobeBadge: s.wardrobeBadge + 1 })),
  clearWardrobe: () => set({ wardrobeBadge: 0 }),
}));
