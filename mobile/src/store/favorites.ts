import { create } from 'zustand';

/** A bump signal so realtime events (item:available) can ask an open FavoritesScreen to
 * reload + clear stale badges, without holding the list in global state. */
interface FavoritesSignal {
  refreshAt: number;
  bump: () => void;
}

let tick = 0;

export const useFavoritesSignal = create<FavoritesSignal>((set) => ({
  refreshAt: 0,
  bump: () => {
    tick += 1;
    set({ refreshAt: tick });
  },
}));
