import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import {
  defaultFeedPosition,
  feedPositionFromStorage,
  normalizeFeedPosition,
} from '../lib/shopFeed';
import type { FeedPosition } from '../lib/shopFeed';

/** Прежний ключ булевого режима. Пишется по-прежнему: старый бандл (откат OTA) читает только его. */
const KEY = 'swap.feedMode.kids';
/** Позиция ленты (D-0.26). Источник правды на диске; `KEY` рядом остаётся зеркалом. */
const POSITION_KEY = 'swap.feedMode.position';

interface FeedModeState {
  /** Позиция ленты (D-0.26): `main` = SWAP Shop, `kids` = SWAP Kids, `free` = SWAP Даром.
   * Без флага `SHOP_FEED` только `kids`/`free` (`main` сворачивается в `free`, см.
   * `normalizeFeedPosition`), с флагом дефолт `main`. Персистится: мама «живёт» в Kids-режиме
   * между сессиями, а после переворота человек остаётся в той ленте, где был.
   *
   * TODO(shop-feed, спек §1.5): серверная позиция `GET/PUT /users/me/feed-position` (плюс флаги
   * разовых показов `shop_switcher_hint_shown`, `free_disc_tip_shown`). Когда ручка появится:
   * после логина читать её и перекрывать диск, в `setFeedPosition` слать PUT fire-and-forget,
   * диск оставить кэшем на холодный старт без сети. */
  feedPosition: FeedPosition;
  /** SWAP Kids (ux-gate 2026-07-15): РЕЖИМ ленты, не фильтр — «две ленты из одной».
   * true → вся лента детская (groups=KIDS), фильтры адаптируются; false → взрослый гардероб.
   * ПРОИЗВОДНОЕ от `feedPosition` (`kids === (feedPosition === 'kids')`), синхронизируется в
   * сеттерах: прежние потребители читают его как раньше. */
  kids: boolean;
  setFeedPosition: (next: FeedPosition) => void;
  /** Прежний сеттер. `true` → `kids`; `false` → выход из Kids в Даром, а если человек и так не в
   * Kids (с флагом: стоит на Shop), позиция не трогается: шторка фильтров шлёт `kids=false`
   * вместе с каждым применением, и это не команда «уйти из магазина». */
  setKids: (v: boolean) => void;
}

/** Человек успел переключить ленту до ответа диска: гидрация тогда не перекрывает его выбор. */
let touched = false;

export const useFeedMode = create<FeedModeState>((set, get) => ({
  feedPosition: defaultFeedPosition(),
  kids: false,
  setFeedPosition: (next) => {
    const position = normalizeFeedPosition(next);
    touched = true;
    set({ feedPosition: position, kids: position === 'kids' });
    AsyncStorage.setItem(POSITION_KEY, position).catch(() => undefined);
    AsyncStorage.setItem(KEY, position === 'kids' ? '1' : '0').catch(() => undefined);
  },
  setKids: (v) => {
    if (v) get().setFeedPosition('kids');
    else if (get().feedPosition === 'kids') get().setFeedPosition('free');
  },
}));

// Гидрация при старте: до ответа стор живёт с дефолтом (общая лента / с флагом Shop), потом
// догоняет. Позиция читается первой; при её отсутствии (установка старше этого ключа) — прежний
// булевый ключ.
Promise.all([AsyncStorage.getItem(POSITION_KEY), AsyncStorage.getItem(KEY)])
  .then(([position, legacyKids]) => {
    if (touched) return;
    const next = feedPositionFromStorage(position, legacyKids);
    useFeedMode.setState({ feedPosition: next, kids: next === 'kids' });
  })
  .catch(() => undefined);
