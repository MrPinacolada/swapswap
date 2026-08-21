import { create } from 'zustand';

/**
 * Благодарность за отданную вещь — экран, который показывается сразу после публикации
 * (owner 2026-08-21).
 *
 * Почему ОТДЕЛЬНЫЙ стор, а не третий вид в `signatureMoment`: тот заведён под ДВА пика воронки
 * («тебя выбрали» / «вещь дома»), завязан на сделку (`dealId`, партнёр, склонения, переход в
 * чат) и по мандату ux-гейта не должен обрастать видами. Тем же путём пошёл
 * `EventAnnouncementHost`: делит с церемонией только техническую обвязку, но не грамматику
 * праздника. Здесь сделки нет вовсе — есть вещь, ушедшая на проверку.
 */
export interface ItemSentCard {
  title: string | null;
  photo: string | null;
}

interface ItemSentState {
  card: (ItemSentCard & { key: number }) | null;
  show: (card: ItemSentCard) => void;
  hide: () => void;
}

let seq = 0;

export const useItemSent = create<ItemSentState>((set) => ({
  card: null,
  show: (card) => {
    seq += 1;
    set({ card: { ...card, key: seq } });
  },
  hide: () => set({ card: null }),
}));
