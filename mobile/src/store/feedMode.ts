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
   * Серверная позиция (спек §1.5, `GET/PUT /users/me/feed-position`): диск — кэш на холодный
   * старт без сети, ответ `/users/me` перекрывает его через `applyServerFeedPosition`, а каждая
   * смена уходит PUT fire-and-forget через порт `installFeedPositionWriter`. Порт, а не импорт
   * `api/users`: стор читают тесты чистых функций без RN, а API-клиент тянет AppState. Обе
   * половины подключает `store/feedModeSync` (из App.tsx), только под флагом. */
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

/** Человек успел переключить ленту до ответа диска или сервера: ни гидрация, ни `/users/me`
 * тогда не перекрывают его выбор — локальное значение источник правды до ответа PUT и после. */
let touched = false;
/** Сервер уже ответил: поздняя гидрация диска не должна откатить его ответ. */
let serverApplied = false;

/** Серверная запись позиции. Ставится снаружи (`store/feedModeSync`), пока не стоит — смена
 * ленты живёт только на диске, как до Shop. */
let serverWrite: ((position: FeedPosition) => void) | null = null;

export const useFeedMode = create<FeedModeState>((set, get) => ({
  feedPosition: defaultFeedPosition(),
  kids: false,
  setFeedPosition: (next) => {
    const position = normalizeFeedPosition(next);
    touched = true;
    const changed = position !== get().feedPosition;
    set({ feedPosition: position, kids: position === 'kids' });
    AsyncStorage.setItem(POSITION_KEY, position).catch(() => undefined);
    AsyncStorage.setItem(KEY, position === 'kids' ? '1' : '0').catch(() => undefined);
    // Сервер — fire-and-forget и только на реальную смену: шторка фильтров шлёт `setKids(false)`
    // с каждым применением, и это не повод дёргать ручку.
    if (changed) serverWrite?.(position);
  },
  setKids: (v) => {
    if (v) get().setFeedPosition('kids');
    else if (get().feedPosition === 'kids') get().setFeedPosition('free');
  },
}));

export function installFeedPositionWriter(write: ((p: FeedPosition) => void) | null): void {
  serverWrite = write;
}

/**
 * Позиция с сервера (`/users/me.feed_position`). Перекрывает диск, но не выбор человека в этой
 * сессии (`touched`); чужое значение сворачивается `normalizeFeedPosition` (без флага `main` →
 * `free`). Диск при этом догоняет сервер: следующий холодный старт без сети встанет туда же.
 */
export function applyServerFeedPosition(raw: unknown): void {
  if (touched || raw == null) return;
  serverApplied = true;
  const position = normalizeFeedPosition(raw);
  if (position === useFeedMode.getState().feedPosition) return;
  useFeedMode.setState({ feedPosition: position, kids: position === 'kids' });
  AsyncStorage.setItem(POSITION_KEY, position).catch(() => undefined);
  AsyncStorage.setItem(KEY, position === 'kids' ? '1' : '0').catch(() => undefined);
}

/** Только для тестов: вернуть стор в «ещё не трогали». */
export function resetFeedPositionTouchedForTests(): void {
  touched = false;
  serverApplied = false;
}

// Гидрация при старте: до ответа стор живёт с дефолтом (общая лента / с флагом Shop), потом
// догоняет. Позиция читается первой; при её отсутствии (установка старше этого ключа) — прежний
// булевый ключ.
Promise.all([AsyncStorage.getItem(POSITION_KEY), AsyncStorage.getItem(KEY)])
  .then(([position, legacyKids]) => {
    if (touched || serverApplied) return;
    const next = feedPositionFromStorage(position, legacyKids);
    useFeedMode.setState({ feedPosition: next, kids: next === 'kids' });
  })
  .catch(() => undefined);
