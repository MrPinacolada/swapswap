import { create } from 'zustand';

/** A bump signal so realtime events (item:available) can ask an open FavoritesScreen to
 * reload + clear stale badges, without holding the list in global state. */
interface FavoritesSignal {
  refreshAt: number;
  bump: () => void;
  /** D-89: пульс сердца на табе «Избранное» — включается вместе с баннером «сердечко ≠ заявка»
   * и живёт, пока юзер не зайдёт в таб (дисмисс баннера пульс НЕ гасит — это второй слой
   * сигнала, переживающий баннер). Session-scoped: не persist — на новом старте баннер уже
   * не показывается, и пульсу не от чего стартовать. */
  hintPulse: boolean;
  startHintPulse: () => void;
  stopHintPulse: () => void;
}

let tick = 0;

export const useFavoritesSignal = create<FavoritesSignal>((set) => ({
  refreshAt: 0,
  bump: () => {
    tick += 1;
    set({ refreshAt: tick });
  },
  hintPulse: false,
  startHintPulse: () => set({ hintPulse: true }),
  stopHintPulse: () => set({ hintPulse: false }),
}));
