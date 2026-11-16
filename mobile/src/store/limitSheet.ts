import { create } from 'zustand';

import type { LimitCopy } from '../lib/limitSheet';

/** Что показать на шторке исчерпания и что делают её кнопки (SPEC-2, шаг 6). Кнопки — замыкания
 *  вызывающего экрана: у шторки своей навигации нет (она живёт вне NavigationContainer). */
export interface LimitSheetData extends LimitCopy {
  /** «от 49 ₽»; `null` — цены нет (iOS, касса не ответила). */
  priceFrom: number | null;
  openNow: () => void;
  onTakeItem: () => void;
}

interface State {
  shown: LimitSheetData | null;
  /** Растёт на каждый показ: тот же текст второй раз подряд тоже должен открыть шторку. */
  seq: number;
  show: (data: LimitSheetData) => void;
}

export const useLimitSheet = create<State>((set) => ({
  shown: null,
  seq: 0,
  show: (data) => set((s) => ({ shown: data, seq: s.seq + 1 })),
}));
