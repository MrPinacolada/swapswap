/**
 * Вкладка «Стиль» без мигания состояний (владелец 21.10: «видно, как дёргаются стейты»).
 *
 * Карта знака (`GET /stars/card`) живёт здесь, а не в экране (анкета мудборда v4 — свой стор
 * `store/mood4`):
 * - грузятся сразу при входе в приложение (`TabNavigator2`), вкладка открывается уже с данными;
 * - последнее известное лежит на телефоне: холодный старт рисует его сразу и тихо обновляет;
 * - экраны, которые меняют мудборд или знак, кладут свежее сюда — вкладка не показывает старое
 *   на кадр после возврата;
 * - выход из аккаунта стирает всё (`clearStyleTab` из `signOut`): это данные ЭТОГО человека.
 *
 * `null` — «ещё не знаем» (вкладка рисует заглушку той же формы), `'none'` — знака нет.
 *
 * Коллаж мудборда (волна 5) — тоже здесь, но только в памяти: ссылка на картинку подписанная и
 * живёт минуты, на телефон её писать незачем. `'off'` — коллаж выключен на сервере (404).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { ApiClientError } from '../api/client';
import { getCollage, getStarsCard } from '../api/style';
import type { StarsCard, StyleCollageState } from '../types/style';
import { resetMood4 } from './mood4';

// v2: из кэша ушло прежнее состояние анкеты (`GET /style`, до мудборда v4).
const KEY = 'swap.style_tab.v2';
const OLD_KEY = 'swap.style_tab.v1';
/** Прежний кэш карты знака (до 21.10) — стирается вместе с новым. */
const OLD_CARD_KEY = 'swap.stars_card.v1';

export type StarsSlot = StarsCard | 'none';
export type CollageSlot = StyleCollageState | 'off';

interface StyleTabState {
  stars: StarsSlot | null;
  collage: CollageSlot | null;
  setStars: (stars: StarsSlot) => void;
  refresh: () => Promise<void>;
}

let inflight: Promise<void> | null = null;
/** Растёт на выходе из аккаунта: поздний ответ прошлого аккаунта не ложится в стор. */
let generation = 0;
let hydrated = false;
/** Сессия открыта: прогрев на входе открывает, выход закрывает. Данные, пришедшие после выхода, не
 *  принимаются и на телефон не пишутся (security 21.10, L-5). */
let open = false;

function persist(): void {
  const { stars } = useStyleTab.getState();
  void AsyncStorage.setItem(KEY, JSON.stringify({ stars })).catch(() => undefined);
}

export const useStyleTab = create<StyleTabState>((set) => ({
  stars: null,
  collage: null,
  setStars: (stars) => {
    if (!open) return;
    set({ stars });
    persist();
  },
  refresh: () => {
    if (inflight) return inflight;
    const gen = generation;
    inflight = Promise.allSettled([getStarsCard(), getCollage()])
      .then(([card, collage]) => {
        if (gen !== generation) return;
        const patch: Partial<Pick<StyleTabState, 'stars'>> = {};
        if (card.status === 'fulfilled') patch.stars = card.value;
        else if (card.reason instanceof ApiClientError && card.reason.code === 'no_sign') patch.stars = 'none';
        if (collage.status === 'fulfilled') set({ collage: collage.value });
        else if (collage.reason instanceof ApiClientError && collage.reason.status === 404) set({ collage: 'off' });
        if (Object.keys(patch).length) {
          set(patch);
          persist();
        }
      })
      .finally(() => {
        inflight = null;
      });
    return inflight;
  },
}));

/** Последнее известное с телефона — один раз за сессию, не поверх уже пришедшего с сервера. */
export async function hydrateStyleTab(): Promise<void> {
  if (hydrated) return;
  hydrated = true;
  const gen = generation;
  const raw = await AsyncStorage.getItem(KEY).catch(() => null);
  if (gen !== generation || !raw) return;
  try {
    const cached = JSON.parse(raw) as { stars?: StarsSlot | null };
    const cur = useStyleTab.getState();
    useStyleTab.setState({ stars: cur.stars ?? cached.stars ?? null });
  } catch {
    // битый кэш — просто ждём сервер
  }
}

/** Прогрев на входе в приложение: сначала телефон, затем сервер. */
/** Сессия этого человека началась: стор принимает данные. */
export function openStyleTab(): void {
  open = true;
}

export function warmStyleTab(): void {
  openStyleTab();
  void hydrateStyleTab().then(() => useStyleTab.getState().refresh());
}

export function clearStyleTab(): void {
  generation += 1;
  inflight = null;
  hydrated = false;
  open = false;
  useStyleTab.setState({ stars: null, collage: null });
  resetMood4();
  for (const key of [KEY, OLD_KEY, OLD_CARD_KEY]) void AsyncStorage.removeItem(key).catch(() => undefined);
}
