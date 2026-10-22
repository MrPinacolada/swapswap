/**
 * Живая сборка коллажа по сокету (волна 5, 1.4): `mood:progress`, `mood:ready`, `mood:failed`.
 * Экран сборки слушает этот стор и параллельно опрашивает `GET /style/collage` раз в 3 с — сокет
 * может молчать (фон, смена сети), опрос не даёт экрану зависнуть.
 */
import { create } from 'zustand';

import type { CollageStep } from '../types/style';

export interface MoodLiveEvent {
  buildId: number;
  kind: 'progress' | 'ready' | 'failed';
  step: CollageStep | null;
  error: string | null;
  /** Растёт на каждом событии: одинаковые подряд тоже доходят до подписчиков. */
  seq: number;
}

interface MoodLiveState {
  last: MoodLiveEvent | null;
  push: (e: Omit<MoodLiveEvent, 'seq'>) => void;
}

let seq = 0;

export const useMoodLive = create<MoodLiveState>((set) => ({
  last: null,
  push: (e) => {
    seq += 1;
    set({ last: { ...e, seq } });
  },
}));
