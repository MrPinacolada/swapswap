import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { KIDS_SIZES_KEY, parseKidsSizes, serializeKidsSizes } from '../lib/kidsSizes';

/**
 * M7: последний выбор роста и размера обуви в детской ленте Даром (правила — `lib/kidsSizes`).
 * Пишется на каждом «Показать вещи» в детском режиме, в том числе пустым списком: «любой» —
 * тоже выбор, и после него прежний рост возвращаться не должен.
 */
interface KidsSizesState {
  sizes: string[];
  /** Диск прочитан. До этого `sizes` — пустой дефолт, а не выбор человека. */
  hydrated: boolean;
  remember: (sizes: string[]) => void;
}

let touched = false;

export const useKidsSizes = create<KidsSizesState>((set) => ({
  sizes: [],
  hydrated: false,
  remember: (sizes) => {
    touched = true;
    const next = parseKidsSizes(serializeKidsSizes(sizes));
    set({ sizes: next, hydrated: true });
    AsyncStorage.setItem(KIDS_SIZES_KEY, serializeKidsSizes(next)).catch(() => undefined);
  },
}));

AsyncStorage.getItem(KIDS_SIZES_KEY)
  .then((raw) => {
    // Человек успел выбрать до ответа диска — его выбор новее записи.
    if (touched) return;
    useKidsSizes.setState({ sizes: parseKidsSizes(raw), hydrated: true });
  })
  .catch(() => useKidsSizes.setState({ hydrated: true }));
