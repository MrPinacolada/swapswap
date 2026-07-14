import { create } from 'zustand';

/** Bug #4 (тот же класс, что QS-H1): мутации ВНЕ FeedScreen (reclaim пропущенного и т.п.) не
 * доходили до локального state ленты — дека жила до смены фильтра/города. Bump-сигнал (точное
 * зеркало useFavoritesSignal): FeedScreen подписан и делает полный reset-путь `setItems(null) →
 * load()` (SwipeDeck ремоунтится через скелетон — его внутренний cursor сбрасывается). */
interface FeedSignal {
  refreshAt: number;
  bump: () => void;
}

let tick = 0;

export const useFeedSignal = create<FeedSignal>((set) => ({
  refreshAt: 0,
  bump: () => {
    tick += 1;
    set({ refreshAt: tick });
  },
}));
