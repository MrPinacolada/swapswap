import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

const KEY = 'swap.feedMode.kids';

interface FeedModeState {
  /** SWAP Kids (ux-gate 2026-07-15): РЕЖИМ ленты, не фильтр — «две ленты из одной».
   * true → вся лента детская (groups=KIDS), фильтры адаптируются; false → взрослый гардероб.
   * Персистится: мама «живёт» в Kids-режиме между сессиями. */
  kids: boolean;
  setKids: (v: boolean) => void;
}

export const useFeedMode = create<FeedModeState>((set) => ({
  kids: false,
  setKids: (v) => {
    set({ kids: v });
    AsyncStorage.setItem(KEY, v ? '1' : '0').catch(() => undefined);
  },
}));

// Гидрация при старте: до ответа стор живёт с дефолтом false (лента общая), потом догоняет.
AsyncStorage.getItem(KEY)
  .then((v) => {
    if (v === '1') useFeedMode.setState({ kids: true });
  })
  .catch(() => undefined);
